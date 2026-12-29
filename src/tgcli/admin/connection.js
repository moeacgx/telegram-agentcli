// 轮询仅刷新配置摘要，离开编辑步骤即清空输入。
const connectionPage = (() => {
  const byId = id => document.getElementById(id);
  const form = byId('connection-form');
  const api = byId('api-mode');
  const proxy = byId('proxy-mode');
  const timeout = byId('proxy-timeout');
  const remote = byId('remote-auth');
  const result = byId('config-result');

  function updateFields() {
    const custom = byId('custom-api');
    const address = byId('custom-proxy');
    custom.hidden = custom.disabled = api.value !== 'custom';
    address.hidden = address.disabled = ['keep', 'direct'].includes(proxy.value);
    byId('proxy-secret-label').hidden = proxy.value === 'socks4';
  }

  function submit(save) {
    const values = {proxy: proxy.value};
    if (!timeout.disabled) values.timeout = timeout.value;
    if (!byId('custom-proxy').disabled) {
      values.host = byId('proxy-host').value;
      values.port = byId('proxy-port').value;
      values.username = byId('proxy-user').value;
      if (proxy.value !== 'socks4') values.password = byId('proxy-secret').value;
    }
    if (!remote.disabled) values.code = byId('config-code').value;
    if (save) {
      values.api = api.value;
      if (api.value === 'custom') {
        values.api_id = byId('api-id').value;
        values.api_hash = byId('api-hash').value;
      }
      values.confirmed = byId('config-confirm').checked;
    }
    result.textContent = '';
    send(save ? 'config_save' : 'config_check', values);
  }

  function render(data, changed, action) {
    const info = data.connection;
    byId('connection').hidden = !info;
    form.hidden = data.step !== 'configure';
    if (changed) {
      form.reset();
      updateFields();
      result.textContent = '';
    }
    if (!info) return;
    const file = info.custom_file ? 'TG_CONFIG_FILE 指定的文件' : '~/.config/telegram-agentcli/.env';
    byId('connection-state').textContent = '当前设置 · ' + info.api + ' · ' + info.proxy;
    byId('connection-issues').textContent = info.issues.join('\n');
    const access = info.remote ? '远程检查和保存需要独立的管理员授权。' :
      '打开本机登录链接的人可以检查连接，勾选确认后可以修改共享配置。';
    byId('connection-source').textContent = 'CLI、MCP 和 Skill 的所有账号共用 ' + file + '。' + access;
    const fixed = [...info.api_env, ...info.proxy_env];
    if (info.timeout_env) fixed.push('TELEGRAM_PROXY_TIMEOUT');
    let note = fixed.length ? '环境变量优先，相关设置只能在运行设备上修改：' + fixed.join('、') + '。' : '';
    if (info.rdns_env) note += '远程 DNS 由 TELEGRAM_PROXY_RDNS 控制。';
    byId('connection-env').textContent = note;
    api.disabled = info.api_env.length > 0;
    proxy.disabled = info.proxy_env.length > 0;
    timeout.disabled = info.timeout_env;
    timeout.placeholder = info.timeout_env ? '由环境变量设置' : '留空沿用当前设置，默认 10 秒';
    byId('configure').hidden = !form.hidden;
    if (form.hidden) return;
    const save = byId('config-save');
    save.hidden = save.disabled = api.disabled && proxy.disabled && timeout.disabled;
    remote.hidden = remote.disabled = !info.remote;
    if (info.remote) {
      const directory = info.custom_file ? 'TG_CONFIG_FILE 指定文件旁的同名 .tg 目录' : '~/.config/telegram-agentcli/';
      byId('code-file').textContent = '远程检查和保存都需要独立授权。在运行设备的 ' + directory +
        ' 中打开 ' + data.code_file + '，只在这里输入本次授权码。';
    }
    if (action === 'config_check') {
      result.textContent = data.error ? '' : '已与 Telegram 完成 TLS 握手。';
    }
  }

  api.onchange = proxy.onchange = updateFields;
  form.oninput = event => {
    if (['config-confirm', 'config-code'].includes(event.target.id)) return;
    byId('config-confirm').checked = false;
    result.textContent = '';
  };
  byId('config-check').onclick = () => submit(false);
  form.onsubmit = event => {
    event.preventDefault();
    submit(true);
  };
  return {render};
})();
