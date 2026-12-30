/* The AI settings page only contacts the PC service. No API key is returned to the page. */
(function () {
  'use strict';
  const { api, clear, el, qs, toast } = BM;
  const LABEL = { local: '本机模型', map: 'MAP 云端', mock: '演示模拟' };
  const KEY_SOURCE = { env: '来自环境变量', session: '仅本次会话', dpapi: '已在 Windows 加密保存' };
  const WHY = {
    auth: '账号或密钥无权限', network: '网络连接失败', timeout: '云端超时',
    rate_limited: '请求较多', invalid_response: '返回内容无法核对', provider_error: '模型服务暂不可用',
    too_large: '响应超出限制', model_not_found: '模型不可用',
  };
  const ICONS = {
    local: '<rect x="3" y="4" width="18" height="13" rx="2.8"/><path d="M8 21h8m-4-4v4M8 10l3 2.7 5-5"/>',
    map: '<path d="M7.5 18H6a4.5 4.5 0 0 1-.7-9A7 7 0 0 1 19 10a4 4 0 0 1-1 8h-1.5"/><path d="M12 21V11m-3.5 3.5L12 11l3.5 3.5"/>',
    mock: '<path d="M5.6 9A3.5 3.5 0 1 1 10 4.8a9 9 0 0 1 4 0A3.5 3.5 0 1 1 18.4 9C24 22 0 22 5.6 9Z"/><path d="M9 10.5v.4m6-.4v.4M11 14q1 1 2 0"/>',
  };

  function icon(provider) {
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[provider]}</svg>`;
  }

  // Inline, static illustration. All values from the service use textContent.
  const BEAR = `<svg class="privacy-bear" viewBox="0 0 250 136" aria-hidden="true">
    <path d="M19 112C-8 65 43 30 77 38c24-44 102-44 122 5 39-2 58 35 31 69Z" fill="#fbce8f" opacity=".38"/>
    <g fill="#f7bc68"><path d="m48 22 4 10 10 3-10 4-4 10-4-10-10-4 10-3zM215 60l3 8 8 2-8 3-3 8-3-8-8-3 8-2z"/><circle cx="72" cy="18" r="3"/><circle cx="31" cy="65" r="3"/></g>
    <path d="M15 103q-2-9 9-10 2-16 18-13 13 2 13 14 9-1 11 9Z" fill="#fffaf1"/>
    <path d="M187 16q-13 21 9 29-17 11-26-6-7-16 17-23Z" fill="#f7ba61"/>
    <ellipse cx="123" cy="120" rx="99" ry="8" fill="#995529" opacity=".1"/>
    <g stroke="#ad693d" stroke-width="2" stroke-linecap="round">
      <circle cx="83" cy="46" r="17" fill="#e3a366"/><circle cx="83" cy="46" r="9" fill="#ffc5a2" stroke="none"/>
      <circle cx="150" cy="46" r="17" fill="#e3a366"/><circle cx="150" cy="46" r="9" fill="#ffc5a2" stroke="none"/>
      <path d="M67 77c1-60 97-61 99 0 2 48-99 47-99 0Z" fill="#f3bb7e"/>
      <ellipse cx="116" cy="80" rx="18" ry="13" fill="#fff0ce" stroke="none"/>
      <g stroke="#5d402e" stroke-width="3" fill="none"><path d="M88 67q6 7 12 0m32 0q6 7 12 0"/><path d="M109 80q7 8 14 0" stroke-width="2"/></g>
      <path d="M111 74q5-3 10 0-1 6-5 6t-5-6" fill="#68432c" stroke="none"/>
      <g fill="#ee9070" stroke="none"><ellipse cx="85" cy="77" rx="7" ry="4"/><ellipse cx="147" cy="77" rx="7" ry="4"/></g>
      <path d="M41 113c4-32 44-19 70-14s66-12 83 0q16 7 11 19H49q-9 0-8-5Z" fill="#7fb69f" stroke="#488570"/>
      <path d="M79 92q-5 3-6 12c0 10 21 8 23 0 2-11-9-17-17-12Z" fill="#f5bd84"/>
      <path d="M108 111q8-9 16-3t16-1" stroke="#d6edda" fill="none" stroke-width="4"/>
    </g>
    <g transform="rotate(10 181 87)"><path d="M181 59q12 8 28 11v21q0 17-28 30-28-13-28-30V70q16-3 28-11Z" fill="#306e5e" stroke="#fff5da" stroke-width="4"/>
      <path d="M181 101C149 82 175 73 181 84c6-11 32-2 0 17Z" fill="#ffcf9c"/></g></svg>`;

  const OPTIONS = [
    ['local', '在电脑上解读，不发往云端'],
    ['map', '先看抽帧，每次发送前确认'],
    ['mock', '预设示例，仅供体验界面'],
  ];

  const TEMPLATE = `<section class="privacy-home">
    <div class="privacy-lead card">
      <div class="privacy-intro"><div>
        <div class="privacy-status-line"><span id="privacyMode" class="pill good"></span><span id="privacyDemo" class="privacy-demo" hidden>演示会话 · 设置不影响日常使用</span></div>
        <h2 id="privacyTitle"></h2><p id="privacyLine"></p>
      </div>${BEAR}</div>
      <fieldset class="privacy-providers" id="aiProviders"><legend>选择解读方式</legend>
      ${OPTIONS.map(([id, hint]) => `<label class="privacy-provider ${id}" id="choice-${id}">
        <input type="radio" name="provider" value="${id}"><i>${icon(id)}</i>
        <span><b>${LABEL[id]}</b><small>${hint}</small></span><span class="provider-mark" aria-hidden="true"></span></label>`).join('')}
      </fieldset>
    </div>
    <div id="settingsError" role="alert" hidden></div>
    <div class="privacy-columns">
      <div class="privacy-stack">
        <section class="card" id="offlineCard">
          <div class="card-head"><h2 id="localTitle">本机解读</h2><span class="spacer"></span><span class="pill plain" id="localState"></span></div>
          <p id="localInfo"></p>
          <div class="privacy-actions"><a class="btn primary" href="#/events" id="toEvents">去事件中心</a><button id="probeLocal" class="btn ghost" type="button">检查运行环境</button></div>
          <details class="privacy-detail" id="localHelp"><summary>本机解读需要哪些文件？</summary>
            <p>使用本机 MiniCPM-V 4.7 1B，需要模型、视觉投影文件和 llama-server。离线体验包不附带模型权重。请按使用说明放入 <code>app/models/vision/</code>，然后再检查。</p>
          </details>
        </section>
        <section class="card" id="cloudCard" hidden>
          <div class="card-head"><h2>允许发送哪些内容</h2><span class="spacer"></span><button class="btn ghost small" id="revokeAll" type="button">撤回全部授权</button></div>
          <p class="privacy-copy">勾选即授权。只有在开启云端后，才可手动发起请求。</p>
          <label class="privacy-line"><input type="checkbox" id="allowText"><span><b>固定提示词</b><small>只包含解读规则或测试文字，不含问答和照护记录。</small></span></label>
          <label class="privacy-line"><input type="checkbox" id="allowFrames"><span><b>片段抽帧</b><small>最多 6 张，每张不超过 120 KB。每次先在电脑上预览。</small></span></label>
          <div class="privacy-blocked">不发送整段录像、声音和照护记录。</div>
          <label class="privacy-line switch-row"><span><b>开启云端</b><small id="cloudSwitchHint">请先授权固定提示词。</small></span><input type="checkbox" id="cloudSwitch" class="privacy-switch" role="switch"></label>
        </section>
        <section class="card" id="mapCard" hidden>
          <div class="card-head"><h2>MAP 连接</h2><span class="spacer"></span><span class="pill plain" id="keyState"></span></div>
          <label class="privacy-label" for="mapModel">视觉模型</label>
          <select id="mapModel" class="privacy-input"></select>
          <p class="privacy-copy" id="modelInfo">默认 MiniCPM-V-4.7-35B-A3B；候选型号需在账号中开通，查询模型清单可核对权限。</p>
          <div id="keyEditor">
            <label class="privacy-label" for="mapKey">API Key</label>
            <div class="key-line"><input class="privacy-input" id="mapKey" type="password" autocomplete="off" maxlength="256" autocapitalize="off" spellcheck="false" placeholder="输入后只写入，不回显">
            <button class="btn" type="button" id="keySave">保存密钥</button></div>
            <label class="privacy-check" id="persistLine" hidden><input id="persistKey" type="checkbox">用此 Windows 账户加密保存</label>
            <p class="privacy-copy" id="keyInfo"></p>
            <button class="btn danger small" type="button" id="keyClear" hidden>清除密钥</button>
          </div>
          <p class="privacy-copy" id="envHint" hidden>密钥由系统环境变量管理。要更换或移除，请在系统中更新后重启应用。</p>
          <div class="privacy-actions"><button class="btn ghost small" id="listModels" type="button">查询模型清单</button><button class="btn ghost small" id="probeMap" type="button">测试连接</button><a class="btn primary small" href="#/events" id="mapToEvents">去预览片段</a></div>
          <p class="privacy-copy">仅当你点选时连接 api.modelbest.cn。测试发送一次固定文字 ping，可能产生费用。</p>
          <p class="privacy-copy" id="mapFeedback" role="status"></p>
        </section>
      </div>
      <aside class="privacy-stack">
        <section class="card" id="usageCard">
          <div class="card-head"><h2>本次会话用量</h2><span class="spacer"></span><button type="button" class="btn ghost small" id="resetUsage">清空统计</button></div>
          <div class="privacy-metrics"><div><b id="usedReviews">0</b><span>完成解读</span></div><div><b id="usedFrames">0</b><span>发送画面</span></div><div><b id="usedBytes">0 B</b><span>发送数据</span></div></div>
          <div id="usageList"></div>
          <p class="privacy-copy">只统计次数和用量，关闭程序后清空。清空不影响平台账单。</p>
          <div id="runningTasks"></div>
        </section>
        <section class="card privacy-note">
          <div class="card-head"><h2>关于宝宝的画面</h2></div>
          <p>相机独立看护，解读不会改变提醒级别。看不清时，请回看原片。</p>
          <p>原片留在相机。使用云端时，图片中可见的人脸和家中物品也会发出。已经发出的内容无法撤回。</p>
          <p>解读只在本次会话缓存。主动导出成长日记时，文件会包含当时的摘录和来源。</p>
          <button class="btn ghost small" id="manageMap" type="button">管理云端设置</button>
        </section>
      </aside>
    </div>
  </section>`;


  function bytes(n) {
    if (n < 1000) return n + ' B';
    if (n < 1000000) return (n / 1000).toFixed(1) + ' KB';
    return (n / 1000000).toFixed(2) + ' MB';
  }

  function render(view) {
    view.innerHTML = TEMPLATE;
    const get = (id) => qs('#' + id, view);
    const show = (id, visible) => { get(id).hidden = !visible; };
    const text = (id, value) => { get(id).textContent = value; };
    const root = qs('.privacy-home', view);
    let status, stopped = false, writing = false, probing = false, expanded = false;
    let timer, serial = 0, message = '', modelList = null;
    root.inert = true;

    function error(message) {
      const node = clear(get('settingsError'));
      node.hidden = !message;
      if (message) node.append(BM.noticeBox('设置未完成', message));
    }

    function usage(data) {
      const counts = { reviews: 0, frames: 0, sent: 0 };
      const list = clear(get('usageList'));
      for (const row of data.usage) {
        if (row.task === 'clip_review') counts.reviews += row.success;
        counts.frames += row.frames;
        counts.sent += row.bodyBytes;
        const title = { clip_review: '片段', test: '连接测试', models: '模型清单' }[row.task];
        const item = el('div', 'privacy-count');
        item.append(el('b', null, LABEL[row.provider] + ' · ' + title),
          el('span', null, `成功 ${row.success} · 失败 ${row.failed} · 取消 ${row.cancelled}`));
        const details = [`平均 ${(row.averageMs / 1000).toFixed(1)} 秒`];
        if (row.provider === 'map') {
          details.push(`尝试 ${row.attempts} 次`, `${row.textChars} 字`);
          if (row.tokens) details.push(`${row.tokens} tokens`);
        }
        if (row.timeouts) details.push(`超时 ${row.timeouts} 次`);
        item.append(el('small', null, details.join(' · ')));
        list.append(item);
      }
      text('usedReviews', counts.reviews);
      text('usedFrames', counts.frames);
      text('usedBytes', bytes(counts.sent));
      get('resetUsage').disabled = !data.usage.length;
      const tasks = clear(get('runningTasks'));
      for (const job of data.running) {
        const line = el('div', 'privacy-task');
        const btn = el('button', 'btn small ghost', '取消任务');
        btn.type = 'button';
        btn.addEventListener('click', () => change('cancel', { requestId: job.requestId }, '已请求取消'));
        line.append(el('span', null, LABEL[job.provider] + ' · 处理中'), btn);
        tasks.append(line);
      }
    }

    function paint(data) {
      status = data;
      const { active, cloudEnabled, consent, map, demo } = data;
      const scopes = consent.scopes;
      const isMap = active === 'map';
      const simulated = active === 'mock';
      const cloudVisible = isMap || expanded || cloudEnabled;
      const local = data.providers.find((p) => p.id === 'local');
      const textOk = scopes.includes('text');
      const framesOk = scopes.includes('frames');
      const canTest = isMap && cloudEnabled && textOk && map.keyConfigured;
      const ready = canTest && framesOk;
      get('privacyMode').className = 'pill ' + (cloudEnabled ? 'warn' : 'good');
      text('privacyMode', cloudEnabled ? '云端已开启' : '云端已关闭');
      show('privacyDemo', demo);
      text('privacyTitle', isMap ? '每次发送，都由你确认' : simulated ? '用模拟片段熟悉解读流程' : '在这台电脑上看懂片段');
      text('privacyLine', isMap
        ? (ready ? '已准备好。去事件中心选择一段录像，先看画面再决定。' : '设置授权、云端连接和密钥后，可逐次预览并确认发送。')
        : simulated ? '解读来自预设示例，不能用来评估模型表现。' : '点选录像才开始分析。画面留在本机和相机之间。');
      for (const [value] of OPTIONS) {
        const node = get('choice-' + value);
        node.hidden = value === 'mock' && !demo;
        qs('input', node).checked = active === value;
      }
      show('offlineCard', !isMap);
      show('mapCard', cloudVisible);
      show('cloudCard', cloudVisible);
      show('manageMap', !isMap && !cloudEnabled);
      text('manageMap', expanded ? '收起云端设置' : '管理云端设置');
      get('manageMap').setAttribute('aria-expanded', String(cloudVisible));
      get('manageMap').setAttribute('aria-controls', 'cloudCard mapCard');
      text('localTitle', simulated ? '演示模拟' : '本机解读');
      text('localState', simulated ? '非真实推理' : local.available ? '运行文件齐全' : '需要本机模型');
      get('localState').className = 'pill ' + (simulated || !local.available ? 'warn' : 'good');
      text('localInfo', simulated
        ? '演示模拟仅展示解读样式和帧定位。切换到本机模型后，合成画面也可以用于实际推理。'
        : local.available ? 'MiniCPM-V 4.7 1B 会从片段选取六张画面，给出描述和回放位置。无需云端密钥。'
          : '尚未找到完整的本机模型文件。看护和回放不受影响。' + (demo ? ' 也可选择演示模拟体验界面。' : ''));
      show('probeLocal', !simulated);
      show('localHelp', !simulated);
      get('allowText').checked = textOk;
      get('allowFrames').checked = framesOk;
      get('revokeAll').disabled = !consent.granted && !cloudEnabled;
      get('cloudSwitch').checked = cloudEnabled;
      get('cloudSwitch').disabled = !cloudEnabled && (!textOk || !isMap);
      text('cloudSwitchHint', cloudEnabled ? '关闭后停止新的云端请求。可另外撤回授权。'
        : !isMap ? '选择 MAP 云端后可开启。' : textOk ? '开启后仍需逐次确认发送画面。' : '请先授权固定提示词。');
      const select = get('mapModel');
      if (!select.options.length) {
        for (const name of map.candidates) select.add(new Option(name, name));
      }
      select.value = map.model;
      if (modelList !== null) {
        const names = modelList.filter((m) => m.supportsReview).map((m) => m.id);
        text('modelInfo', names.length ? '已查到可用视觉模型 · ' + names.join('、') : '该账号清单里没有已知的视觉模型。');
      } else text('modelInfo', '默认 MiniCPM-V-4.7-35B-A3B。这里只列出候选型号，可手动查询账号的模型清单。');
      const managed = map.keySource === 'env';
      text('keyState', KEY_SOURCE[map.keySource] || '未配置密钥');
      get('keyState').className = 'pill ' + (map.keyConfigured ? 'good' : 'plain');
      show('keyEditor', !managed);
      show('envHint', managed);
      show('persistLine', map.canPersist);
      show('keyClear', map.keyConfigured && !managed);
      get('keySave').disabled = !get('mapKey').value;
      text('keyInfo', map.canPersist
        ? '默认只用到程序退出。选择仅本次使用会替换并删除之前的加密密钥。'
        : '密钥只用于本次会话，程序退出后清除。');
      get('probeMap').disabled = get('listModels').disabled = !canTest || probing;
      get('probeLocal').disabled = probing;
      show('mapToEvents', ready);
      text('mapFeedback', message || (data.connection?.provider === 'map' ? data.connection.message : ''));
      usage(data);
      if (data.policyWarning) error('设置文件无法核对，本次会话已关闭云端。请检查本机配置目录。');
      root.inert = false;
    }

    async function sync() {
      if (writing || stopped) return;
      const seq = ++serial;
      try {
        const [data, overview] = await Promise.all([api('/api/ai/status'), api('/api/overview').catch(() => null)]);
        if (stopped || seq !== serial) return;
        if (overview) BM.updateStatus(overview);
        paint(data);
      } catch (err) {
        if (stopped || seq !== serial) return;
        root.inert = false;
        error(err.message);
        if (!status) {
          get('aiProviders').disabled = true;
          show('offlineCard', false);
        }
      }
    }

    async function change(action, body, success, options) {
      if (writing || stopped || !status) {
        if (!stopped && status) paint(status);
        return;
      }
      writing = true;
      ++serial;
      const focus = document.activeElement;
      root.setAttribute('aria-busy', 'true');
      error('');
      message = '';
      try {
        const data = await api('/api/ai/' + action, body, options);
        if (stopped) return;
        if (action === 'key') {
          modelList = null;
          get('persistKey').checked = false;
        }
        const fresh = data.active ? data : await api('/api/ai/status');
        if (stopped) return;
        paint(fresh);
        toast(success);
      } catch (err) {
        if (stopped) return;
        paint(status);
        error(err.message);
        toast(err.message, 'err');
      } finally {
        writing = false;
        if (!stopped) {
          root.removeAttribute('aria-busy');
          if (focus && focus.isConnected && document.activeElement === document.body) focus.focus();
        }
      }
    }

    async function probe(provider, task) {
      if (stopped || writing || probing || !status) return;
      probing = true;
      const model = status.map.model;
      message = task === 'models' ? '正在查询清单…' : '正在检查连接…';
      error('');
      paint(status);
      try {
        const result = await api('/api/ai/' + task, { provider }, { timeout: 31000 });
        if (stopped || status.map.model !== model) return;
        if (task === 'models') {
          modelList = result.models;
          message = result.selectedAvailable ? '当前模型在账号清单中。' : '当前模型未在清单中找到。';
        } else {
          message = result.message + (provider === 'map' ? ` 用时 ${result.latencyMs} 毫秒。` : '');
          toast(message);
        }
      } catch (err) {
        if (stopped) return;
        message = err.message;
        toast(message, 'err');
      } finally {
        probing = false;
        if (!stopped) sync();
      }
    }

    get('aiProviders').addEventListener('change', (event) => {
      const value = event.target.value;
      expanded = false;
      const payload = { provider: value };
      if (value !== 'map') payload.cloudEnabled = false;
      get('mapKey').value = '';
      change('settings', payload, '已选择' + LABEL[value]);
    });
    get('manageMap').addEventListener('click', () => {
      if (!status) return;
      expanded = !expanded;
      if (!expanded) get('mapKey').value = '';
      paint(status);
      if (expanded) get('cloudCard').scrollIntoView({ block: 'nearest' });
    });
    function consent() {
      const scopes = [];
      if (get('allowText').checked) scopes.push('text');
      if (get('allowFrames').checked) scopes.push('frames');
      change('consent', { granted: scopes.length > 0, scopes }, '授权范围已更新');
    }
    get('allowText').addEventListener('change', consent);
    get('allowFrames').addEventListener('change', consent);
    get('revokeAll').addEventListener('click', () => change('consent', { granted: false }, '已撤回授权并关闭云端'));
    get('cloudSwitch').addEventListener('change', (event) => {
      const enabled = event.target.checked;
      change('settings', { cloudEnabled: enabled }, enabled ? '云端已开启，画面仍需逐次确认' : '云端已关闭');
    });
    get('mapModel').addEventListener('change', (event) => change('settings', { map: { model: event.target.value } }, '已更新视觉模型'));
    get('mapKey').addEventListener('input', (event) => { get('keySave').disabled = !event.target.value; });
    get('keySave').addEventListener('click', () => {
      if (writing) return;
      const key = get('mapKey').value;
      get('mapKey').value = '';
      get('keySave').disabled = true;
      if (key) change('key', { key, persist: get('persistKey').checked }, '密钥已更新');
    });
    get('keyClear').addEventListener('click', () => {
      if (!window.confirm('清除这台电脑上的 MAP 密钥？再次连接云端需要重新输入。')) return;
      get('mapKey').value = '';
      change('key', undefined, '密钥已清除', { method: 'DELETE' });
    });
    get('probeLocal').addEventListener('click', () => probe('local', 'test'));
    get('probeMap').addEventListener('click', () => probe('map', 'test'));
    get('listModels').addEventListener('click', () => probe('map', 'models'));
    get('resetUsage').addEventListener('click', () => change('usage/reset', {}, '已清空本次会话的统计'));
    sync();
    timer = setInterval(() => { if (!document.hidden && !writing) sync(); }, 4000);
    return () => {
      stopped = true;
      ++serial;
      clearInterval(timer);
      get('mapKey').value = '';
    };
  }

  BM.pages['/ai'] = { render };
  BM.ai = { LABEL, WHY, bytes };
})();
