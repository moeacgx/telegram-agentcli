const get = id => document.getElementById(id);
const form = get('login-form');
const input = get('value');
const back = document.querySelector('[data-action="back"]');
const cancel = document.querySelector('[data-action="cancel"]');
const ticket = location.hash.slice(1);
const TERMINAL = ['completed', 'partial', 'skipped', 'cancelled', 'failed', 'unknown', 'expired'];
const STORAGE = 'tg-web:';
let session = '';
let taskId = '';
let busy = false;
let activeAction = '';
let queued = '';
let poll;
let deadline = 0;
let timer = null;
let currentStep = '';
let revision = null;

const steps = {
  import: ['批量添加账号', '填写数量即可自动命名，然后逐个扫码或用手机号登录。'],
  batch: ['逐个授权账号', '核对标签后选择登录。每个账号都需要扫码或手机号验证。'],
  partial: ['部分账号登录失败'],
  skipped: ['本批次全部跳过'],
  saving: ['正在保存账号', '已收到扫码确认，正在核对 Telegram 身份。'],
  choose: ['登录 Telegram', '选择一种方式，在这台设备上登录账号。'],
  configure: ['配置 API 和代理', '保存后，使用同一配置文件的所有账号都会采用新设置。'],
  qr: ['扫码登录', '在手机 Telegram 的「设置 → 设备」中选择连接桌面设备。二维码过期后会自动刷新。'],
  phone: ['手机号登录', '请输入带国际区号的手机号，例如 +65 12345678。', '手机号码', 'tel', '获取验证码'],
  code: ['输入登录验证码', '请按 Telegram 提示查收验证码。', '验证码', 'text', '验证并登录'],
  secret: ['完成两步验证', '此账号已开启 Telegram 两步验证。', '两步验证密码', 'password', '完成登录'],
  transfer: ['确认转让所有权', '', '两步验证密码', 'password', '确认转让并提交'],
  completed: ['操作成功'], cancelled: ['操作已取消'], failed: ['操作未完成'],
  unknown: ['请核对操作结果'], expired: ['链接已失效']
};

function storedTask() {
  try {
    const id = sessionStorage.getItem(STORAGE + 'current');
    if (!id) return null;
    const saved = JSON.parse(sessionStorage.getItem(STORAGE + id) || 'null');
    if (!saved || saved.task_id !== id || typeof saved.session !== 'string' || !saved.session) return null;
    return saved;
  } catch {
    return null;
  }
}

function saveTask(id, token) {
  try {
    const previous = sessionStorage.getItem(STORAGE + 'current');
    if (previous && previous !== id) sessionStorage.removeItem(STORAGE + previous);
    sessionStorage.setItem(STORAGE + id, JSON.stringify({task_id: id, session: token}));
    sessionStorage.setItem(STORAGE + 'current', id);
  } catch {}
}

function clearTask() {
  try {
    const id = sessionStorage.getItem(STORAGE + 'current');
    if (id) sessionStorage.removeItem(STORAGE + id);
    if (taskId) sessionStorage.removeItem(STORAGE + taskId);
    sessionStorage.removeItem(STORAGE + 'current');
  } catch {}
  session = '';
  taskId = '';
}

function queuePoll(delay) {
  clearTimeout(poll);
  if (busy || !session || !currentStep || TERMINAL.includes(currentStep)) return;
  poll = setTimeout(() => send('poll'), delay);
}

function render(data) {
  const {step, target} = data;
  const [title, hint, label, type, submit] = steps[step];
  const changed = step !== currentStep || data.revision !== revision;
  currentStep = step;
  revision = data.revision;

  batchPage.render(data);
  connectionPage.render(data, changed, activeAction);
  if (data.batch) {
    get('account').textContent = data.account ? '批量登录 · ' + data.account : '批量登录';
    cancel.textContent = '取消批次';
  } else if (data.account) {
    get('account').textContent = '管理员验证 · ' + data.account;
  }
  get('title').textContent = data.batch && step === 'completed' ? '批次已结束' : title;
  get('hint').textContent = data.message === title + '。' ? '' : data.message || hint || '';
  if (step === 'choose' && data.connection.issues.length) {
    get('hint').textContent = '请先修复以下设置，再选择扫码或手机号登录。';
  }
  if (step === 'transfer') {
    const handle = target.username ? ' @' + target.username : '';
    get('hint').textContent = '会话　' + target.title + '（' + target.chat_id + '）\n接收人　' +
      target.name + handle + '（' + target.user_id + '）\n转让成功后，当前账号将失去所有者权限。';
    document.querySelector('aside').textContent = '请核对会话和接收人的数字 ID，再确认转让。';
  }
  if (data.error) get('error').textContent = data.error;
  else if (changed || TERMINAL.includes(step)) get('error').textContent = '';
  get('choices').hidden = step !== 'choose' || data.connection.issues.length > 0;
  get('qr').hidden = step !== 'qr';
  if (data.image) {
    if (get('qr').getAttribute('src') !== data.image) get('qr').src = data.image;
  } else {
    get('qr').removeAttribute('src');
  }
  form.hidden = !label;
  if (changed) input.value = '';
  if (label) {
    get('label').textContent = label;
    input.type = type;
    input.inputMode = step === 'code' ? 'numeric' : type === 'tel' ? 'tel' : 'text';
    input.autocomplete = step === 'code' ? 'one-time-code' : 'off';
    get('submit').textContent = submit;
    if (changed || data.error) input.focus();
  }
  back.hidden = !['phone', 'code', 'qr', 'configure'].includes(step);
  back.textContent = step === 'configure' ? '放弃修改，返回登录' : '更换登录方式';
  cancel.hidden = TERMINAL.includes(step) || step === 'saving';
  if (TERMINAL.includes(step)) {
    clearTimeout(poll);
    clearInterval(timer);
    timer = null;
    deadline = 0;
    get('timer').textContent = '';
    // 断线后保留当前标签页的凭据，刷新时仅查询原任务。
    if (step !== 'unknown') clearTask();
    return;
  }
  if (typeof data.remaining === 'number') deadline = Date.now() + data.remaining * 1000;
  if (!timer) timer = setInterval(countdown, 1000);
}

function countdown() {
  if (!timer || !deadline) return;
  const remaining = Math.ceil((deadline - Date.now()) / 1000);
  if (remaining <= 0) {
    // 是否过期以服务端为准，避免提交尚未返回时误判。
    get('timer').textContent = '0:00';
    return;
  }
  get('timer').textContent = '剩余 ' + Math.floor(remaining / 60) + ':' + String(remaining % 60).padStart(2, '0');
}

async function send(action, payload = '') {
  if (busy) {
    // 轮询期间用户触发提交等操作时排队，提交进行中不接受新的操作。
    if (action !== 'poll' && action !== 'open' && activeAction === 'poll') {
      queued = {action, payload, step: currentStep, revision};
    }
    return;
  }
  busy = true;
  activeAction = action;
  clearTimeout(poll);
  const value = action === 'submit' ? input.value : payload;
  if (action === 'submit') input.value = '';
  if (action !== 'poll') {
    get('error').textContent = '';
    document.querySelectorAll('button').forEach(button => { button.disabled = true; });
  }
  if (action === 'config_check' || action === 'config_save') {
    get('connection-form').inert = true;
    if (action === 'config_check') get('config-result').textContent = '正在检查连接…';
  }
  try {
    const token = action === 'open' ? ticket : session;
    if (!token) {
      clearTask();
      render({
        step: 'expired',
        message: action === 'open' ? '请从 Agent 或终端提供的完整链接打开。' : '当前标签页的会话已失效，请回到原会话查看任务进度。'
      });
      return;
    }
    const response = await fetch('/action', {
      method: 'POST', cache: 'no-store', redirect: 'error',
      headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token},
      body: JSON.stringify({action, value, step: currentStep, revision})
    });
    if (response.status === 409) {
      get('config-result').textContent = '';
      get('error').textContent = '操作进行中或页面状态已更新，请稍候并核对当前账号。';
      return;
    }
    if (response.status >= 500) {
      render({step: 'unknown', message: '网页服务异常，请回到原会话查询任务结果。'});
      return;
    }
    if (!response.ok) {
      clearTask();
      history.replaceState(null, '', '/');
      render({
        step: 'expired',
        message: action === 'open' ? '链接已使用或过期，请回到原会话查看进度。' : '页面会话已失效或任务已结束，请回到原会话查看进度。'
      });
      return;
    }
    const data = await response.json();
    if (data.session) {
      session = data.session;
      taskId = data.task_id;
      saveTask(taskId, session);
      history.replaceState(null, '', '/');
    } else if (data.task_id) {
      taskId = data.task_id;
    }
    render(data);
  } catch {
    render({step: 'unknown', message: '网页连接已断开，请先回到原会话查询任务结果。'});
  } finally {
    busy = false;
    activeAction = '';
    get('connection-form').inert = false;
    document.querySelectorAll('button').forEach(button => { button.disabled = false; });
    const stillCurrent = queued && queued.step === currentStep && queued.revision === revision;
    if (stillCurrent && !TERMINAL.includes(currentStep)) {
      const next = queued;
      queued = '';
      send(next.action, next.payload);
    } else {
      queued = '';
      countdown();
      queuePoll(currentStep === 'qr' ? 1000 : 1500);
    }
  }
}

for (const button of document.querySelectorAll('[data-action]')) {
  button.onclick = () => send(button.dataset.action);
}
form.onsubmit = event => {
  event.preventDefault();
  send('submit');
};
if (ticket) {
  send('open');
} else {
  const saved = storedTask();
  if (saved) {
    session = saved.session;
    taskId = saved.task_id;
    get('title').textContent = '正在恢复当前步骤…';
    send('poll');
  } else {
    render({step: 'expired', message: '请从 Agent 或终端提供的完整链接打开。'});
  }
}
