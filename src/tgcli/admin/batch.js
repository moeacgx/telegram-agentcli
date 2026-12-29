// 在浏览器中读取 ZIP，只提交用户核对后的标签。
const batchPage = (() => {
  const byId = id => document.getElementById(id);
  const maxText = 16384;
  const decoder = new TextDecoder('utf-8', {fatal: true});
  const states = {
    pending: '待登录', conflict: '标签冲突', completed: '登录成功', failed: '登录失败',
    skipped: '已跳过', duplicate: '重复账号', active: '登录中', unknown: '结果待核对'
  };
  let previous = '';
  let selection = 0;

  async function unzip(buffer) {
    // 按中央目录读取长度，兼容使用数据描述符的 ZIP。
    const view = new DataView(buffer);
    const u16 = offset => view.getUint16(offset, true);
    const u32 = offset => view.getUint32(offset, true);
    const invalid = new Error('请选择根目录仅有 accounts.txt 的普通 ZIP。');
    let end = buffer.byteLength - 22;
    while (end >= 0) {
      if (u32(end) === 0x06054b50 && end + 22 + u16(end + 20) === buffer.byteLength) break;
      end--;
    }
    if (end < 0 || u16(end + 10) !== 1) throw invalid;
    const central = u32(end + 16);
    if (central + 46 > end || u32(central) !== 0x02014b50) throw invalid;
    const local = u32(central + 42);
    if (local + 30 > central || u32(local) !== 0x04034b50) throw invalid;
    const name = (offset, length) => decoder.decode(buffer.slice(offset, offset + length));
    if (name(central + 46, u16(central + 28)) !== 'accounts.txt' ||
        name(local + 30, u16(local + 26)) !== 'accounts.txt') throw invalid;
    const method = u16(central + 10);
    if ((u16(central + 8) & 1) || ![0, 8].includes(method)) {
      throw new Error('请选择未加密的 ZIP（存储或 Deflate）。');
    }
    const start = local + 30 + u16(local + 26) + u16(local + 28);
    const stop = start + u32(central + 20);
    if (stop > central || u32(central + 24) > maxText) throw invalid;
    let stream = new Blob([buffer.slice(start, stop)]).stream();
    if (method === 8) {
      if (!window.DecompressionStream) throw new Error('浏览器不支持解压，请直接选择 TXT。');
      stream = stream.pipeThrough(new DecompressionStream('deflate-raw'));
    }
    const reader = stream.getReader();
    const bytes = new Uint8Array(maxText);
    let size = 0;
    let crc = 0xffffffff;
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      if (size + value.length > maxText) {
        await reader.cancel();
        throw new Error('标签文本不能超过 16 KiB。');
      }
      bytes.set(value, size);
      size += value.length;
      for (const byte of value) {
        crc ^= byte;
        for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
      }
    }
    if (size !== u32(central + 24) || (~crc >>> 0) !== u32(central + 16)) {
      throw new Error('ZIP 校验失败，请重新选择。');
    }
    return bytes.subarray(0, size);
  }

  function reset() {
    selection++;
    byId('labels').value = '';
    byId('filename').textContent = '';
    byId('remove-file').hidden = true;
    byId('error').textContent = '';
  }

  async function choose(files, folder = false) {
    if (!files.length) return;
    reset();
    const current = selection;
    const file = files[0];
    try {
      if (folder && (files.length !== 1 || !/^[^/]+\/accounts\.txt$/.test(file.webkitRelativePath))) {
        throw new Error('请选择根目录只含 accounts.txt 的文件夹。');
      }
      if (files.length !== 1 || !/\.(zip|txt)$/i.test(file.name) || file.size > 262144) {
        throw new Error('请选择一个不超过 256 KiB 的 ZIP 或 TXT。');
      }
      const buffer = await file.arrayBuffer();
      const data = /\.zip$/i.test(file.name) ? await unzip(buffer) : buffer;
      if (data.byteLength > maxText) throw new Error('标签文本不能超过 16 KiB。');
      const text = decoder.decode(data).trim();
      if (current !== selection) return;
      byId('labels').value = text;
      byId('filename').textContent = file.name + ' · ' + file.size + ' 字节';
      byId('remove-file').hidden = false;
    } catch (error) {
      if (current === selection) byId('error').textContent = error.constructor === Error
        ? error.message : '无法读取文件，请检查 ZIP 格式或选择 UTF-8 文本。';
    }
  }

  function item(row, index, editable) {
    const article = document.createElement('article');
    const title = document.createElement('b');
    title.className = row.status;
    title.textContent = row.account + ' · ' + states[row.status];
    article.append(title);
    if (row.message) {
      const note = document.createElement('p');
      note.textContent = row.message;
      article.append(note);
    }
    if (!editable || ['completed', 'duplicate', 'unknown'].includes(row.status)) return article;
    const actions = document.createElement('div');
    actions.className = 'item-actions';
    function button(text, click) {
      const element = document.createElement('button');
      element.textContent = text;
      element.onclick = click;
      actions.append(element);
      return element;
    }
    if (row.status === 'skipped') {
      button('恢复', () => send('restore', String(index)));
    } else {
      if (row.status !== 'conflict') {
        button(row.status === 'failed' ? '重试' : '登录', () => send('start', String(index)));
      }
      const name = document.createElement('input');
      name.value = row.account;
      name.maxLength = 128;
      name.setAttribute('aria-label', '修改标签 ' + row.account);
      name.hidden = row.status !== 'conflict';
      article.append(name);
      const rename = button(name.hidden ? '改名' : '保存标签', () => {
        if (!name.hidden) return send('rename', index + ':' + name.value);
        name.hidden = false;
        rename.textContent = '保存标签';
        name.select();
      });
      button('跳过', () => send('skip', String(index)));
    }
    article.append(actions);
    return article;
  }

  function render(data) {
    const editable = data.step === 'batch';
    byId('batch-import').hidden = data.step !== 'import';
    byId('batch-list').hidden = !data.items?.length;
    document.querySelector('[data-action="list"]').hidden = !data.batch || !data.account || data.step === 'saving';
    if (!data.items?.length) {
      previous = '';
      return;
    }
    const signature = JSON.stringify([editable, data.items]);
    if (signature === previous) return;
    previous = signature;
    byId('counts').textContent = Object.entries(data.summary)
      .map(([key, count]) => (states[key] || '合计') + ' ' + count).join(' · ');
    byId('items').replaceChildren(...data.items.map((row, index) => item(row, index, editable)));
    document.querySelector('[data-action="finish"]').hidden = !editable ||
      data.items.some(row => ['pending', 'conflict'].includes(row.status));
  }

  const drop = byId('drop');
  drop.onclick = () => byId('manifest').click();
  byId('browse-folder').onclick = () => byId('folder').click();
  for (const id of ['manifest', 'folder']) {
    const picker = byId(id);
    picker.onchange = () => {
      choose(Array.from(picker.files), id === 'folder');
      picker.value = '';
    };
  }
  drop.ondragover = event => {
    event.preventDefault();
    drop.classList.add('dragging');
  };
  drop.ondragleave = () => drop.classList.remove('dragging');
  drop.ondrop = event => {
    event.preventDefault();
    drop.classList.remove('dragging');
    choose(event.dataTransfer.files);
  };
  byId('remove-file').onclick = reset;
  const count = byId('batch-count');
  byId('generate-labels').onclick = () => {
    if (!count.validity.valid) {
      byId('error').textContent = '请填写 1 到 50 之间的整数。';
      count.focus();
      return;
    }
    send('generate', String(count.valueAsNumber));
  };
  byId('load-labels').onclick = () => {
    const labels = byId('labels').value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    if (!labels.length || labels.length > 50 || labels.some(label => Array.from(label).length > 64)) {
      byId('error').textContent = '请填写 1 到 50 个标签，每个最多 64 个字符。';
      return;
    }
    const invalid = labels.findIndex(label => !/^[\p{L}\p{N}_][\p{L}\p{N}_-]*$/u.test(label));
    if (invalid !== -1) {
      byId('error').textContent = '第 ' + (invalid + 1) + ' 个标签无效，请使用字母、汉字、数字或下划线，内部可用短横线。';
      return;
    }
    send('import', labels.join('\n'));
  };
  return {render};
})();
