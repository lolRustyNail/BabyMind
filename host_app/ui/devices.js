/* Session reminders and camera settings. Only explicit snapshot requests can fetch a frame. */
(function () {
  'use strict';
  const BM = window.BM;
  const { qs, el, api, toast, stamp8 } = BM;
  let current, subscriber, timer, serial = 0, notified, desktop = false;
  const canNotify = () => 'Notification' in window && Notification.permission === 'granted';
  const deskPanel = qs('#deskPanel');
  BM.parked = () => !!current?.desktop?.parked ||
    (document.documentElement.classList.contains('bm-native-window') &&
     document.documentElement.hasAttribute('data-bm-native-hidden'));

  function updateDesktop(data) {
    const desk = data.desktop;
    const opener = qs('#deskOpen');
    opener.hidden = !desk?.available;
    if (!desk?.available) {
      if (deskPanel.open) deskPanel.close();
      return;
    }
    desktop = false;
    opener.classList.toggle('on', desk.floating);
    qs('#deskFloat').checked = desk.floating;
    qs('#deskNotify').checked = desk.notify;
    const title = !data.online ? data.connecting ? '连接中' : '相机离线'
      : data.age > 3 || Date.now()/1000 - data.updated > 10 ? '数据延迟'
      : data.mode === 'demo' ? '演示设备' : '相机在线';
    const fps = data.online && title !== '数据延迟' && data.fps != null ? ' · ' + data.fps + ' fps' : '';
    qs('#deskStatus').textContent = title + fps;
    const count = data.alerts.items.filter(row => !row.read).length;
    const quiet = Math.ceil(data.alerts.quiet/60);
    qs('#deskCount').textContent = (count ? count + ' 条未读' : '暂无未读') +
      (quiet ? ' · 静音 ' + quiet + ' 分钟' : ' · 松果看护');
  }

  async function desktopAction(button, op) {
    const body = op === 'hide' ? {op} : {op, value:button.checked};
    button.disabled = true;
    try {
      await command('/api/desktop', body);
      if (op === 'hide') deskPanel.close();
    } catch (err) {
      if (current) updateDesktop(current);
      toast(err.message, 'err');
      poll();
    } finally { button.disabled = false; }
  }
  qs('#deskOpen').onclick = () => deskPanel.showModal();
  qs('#deskClose').onclick = qs('#deskRules').onclick = () => deskPanel.close();
  qs('#deskFloat').onchange = e => desktopAction(e.target, 'floating');
  qs('#deskNotify').onchange = e => desktopAction(e.target, 'notify');
  qs('#deskHide').onclick = e => desktopAction(e.target, 'hide');

  function notify(row) {
    if (!desktop || !canNotify() || !row || row.read || row.silent) return;
    try {
      const msg = new Notification('BabyMind · 松果看护', {
        body: row.kind === 'test' ? '测试提醒已送达' : '有新的看护提醒，请打开电脑端查看。',
        tag: 'babymind', silent: true,
      });
      msg.onclick = () => { window.focus(); location.hash = '#/alerts'; msg.close(); };
    } catch (_) {
      desktop = false;
      toast('系统通知未能发送，仍会在应用内提醒。', 'err');
    }
  }

  function banner() {
    if (!current) return;
    const a = current.alerts;
    const pending = a.items.filter(r => !r.read);
    const badge = qs('#unread');
    badge.hidden = !pending.length && !a.quiet;
    badge.textContent = a.quiet ? '静' : String(pending.length);
    qs('#bell').setAttribute('aria-label', '提醒中心 · ' + pending.length + ' 条未读' + (a.quiet ? ' · 已静音' : ''));
    const latest = pending.find(r => !r.silent && !r.resolved && !r.previous_source);
    const box = qs('#alertBanner');
    box.hidden = !latest || !!a.quiet || !!qs('#alertHistory');
    if (box.hidden) return;
    box.classList.toggle('urgent', latest.level === 2);
    const title = qs('#bannerTitle');
    if (title.textContent !== latest.title) title.textContent = latest.title;
    qs('#bannerSub').textContent = stamp8(latest.ts) + ' · 查看 ' + pending.length + ' 条未读提醒 ›';
    qs('#bannerAck').onclick = () => setAlert({op:'ack', id:latest.id});
  }

  function update(data) {
    const parked = BM.parked();
    current = data;
    updateDesktop(data);
    if (BM.parked() !== parked) document.dispatchEvent(new Event('desktopvisibility'));
    BM.updateStatus(data);
    const a = data.alerts;
    if (!a.quiet && notified !== undefined && a.sequence > notified) {
      const next = a.items.find(r => r.id > notified && !r.silent && !r.read && !r.resolved && !r.previous_source);
      if (next && (next.kind === 'test' || data.mode !== 'demo')) notify(next);
    }
    notified = a.sequence;
    banner();
    if (subscriber) subscriber(data);
  }

  async function poll() {
    clearTimeout(timer);
    const id = ++serial;
    try {
      const data = await api('/api/device', undefined, {timeout:5000});
      if (id === serial) update(data);
    } catch (err) {
      if (id === serial) {
        BM.updateStatus({online:false, error:err.message});
        if (current && current.online) update({...current, online:false, mode:'device',
          error:err.message, roi:null, recording:null, audio:null, audio_error:null, age:null, fps:null});
      }
    } finally {
      if (id === serial) timer = setTimeout(poll, 2000);
    }
  }
  async function command(path, body) {
    const data = await api(path, body, {timeout:16000});
    ++serial;
    clearTimeout(timer);
    timer = setTimeout(poll, 800);
    update(data);
  }
  async function setAlert(body) {
    try { await command('/api/alerts', body); }
    catch (err) { toast(err.message, 'err'); poll(); }
  }
  function subscribe(fn) {
    subscriber = fn;
    if (current) fn(current);
    poll();
    return () => { subscriber = null; };
  }
  document.addEventListener('DOMContentLoaded', () => { if (!subscriber) poll(); });
  window.addEventListener('hashchange', banner);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

  const channels = {
    movement: ['动作与位置', '翻身候选、靠近边缘、手近脸、抱起或强活动'],
    view: ['画面与跟踪', '画面不清、取景变化、目标或面部点位丢失'],
    sound: ['疑似哭声 / 高音', '需在相机上开启哭声提示，其他声源也可能触发'],
    system: ['设备异常', '断线与恢复、识别延迟或低帧率、录像或麦克风异常'],
    chime: ['Windows 提示音', '由电脑播放系统提示音，最小化后仍可响铃'],
    desktop: ['桌面通知', '需要系统授权，通知中隐藏具体看护内容'],
  };
  function renderAlerts(view) {
    view.innerHTML = `
      <section class="card device-intro">
        <div class="intro-main"><span class="signal-mark" aria-hidden="true">
          <svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
            <path d="M35 21a11 11 0 0 0-22 0c0 7-4 8-5 12h32c-1-4-5-5-5-12ZM20 38q4 5 8 0M24 6v4M7 10l-3 5m37-5 3 5"/>
          </svg></span>
          <div><h2 id="alertMode">正在读取提醒设置</h2><div class="intro-detail" id="alertDetail"></div></div>
        </div>
        <div class="action-line">
          <button class="btn ghost" id="testAlert">测试提醒</button>
          <button class="btn primary" id="quiet">静音 15 分钟</button>
        </div>
      </section>
      <div class="device-layout alerts-layout">
        <section class="card">
          <div class="card-head"><h2>本次提醒</h2><span class="pill" id="alertCount">—</span>
            <button class="btn small ghost spacer" id="ackAll">全部已读</button></div>
          <div id="alertHistory"></div>
          <p class="hint">保留最近 50 条，退出电脑端后清空。已读只表示看过这条提醒。</p>
        </section>
        <section class="card" id="alertSettings">
          <div class="card-head"><h2>提醒类型</h2><a class="link spacer" href="#/device">相机状态 ›</a></div>
          <div id="ruleList"></div>
          <p class="hint">设置仅本次运行有效。请保持电脑端运行，桌面通知可能受浏览器后台限制或系统免打扰影响。</p>
        </section>
      </div>`;
    const get = id => qs('#' + id, view);
    const list = get('ruleList');
    for (const [key, [title, detail]] of Object.entries(channels)) {
      if (key === 'chime') list.append(el('h3', 'rule-title', '通知方式'));
      const label = el('label', 'rule-row');
      const copy = el('span');
      copy.append(el('strong', null, title), el('small', null, detail));
      const input = el('input', 'rule-switch');
      input.type = 'checkbox';
      input.setAttribute('role','switch');
      input.id = 'rule-' + key;
      input.disabled = true;
      input.onchange = async () => {
        input.disabled = true;
        if (key !== 'desktop') await setAlert({op:'set', key, value:input.checked});
        else if (current?.desktop?.available) await desktopAction(input, 'notify');
        else {
          desktop = false;
          if (input.checked) {
            try { desktop = (await Notification.requestPermission()) === 'granted'; }
            catch (_) { /* unavailable in some application windows */ }
            if (!desktop) toast('系统未允许通知，仍会显示应用内提醒。', 'err');
          }
          input.checked = desktop;
        }
        input.disabled = false;
      };
      label.append(copy, input);
      list.append(label);
    }
    get('ackAll').onclick = () => setAlert({op:'ack', id:0});
    get('testAlert').onclick = () => setAlert({op:'test'});
    get('quiet').onclick = () => setAlert({op:current?.alerts.quiet ? 'resume' : 'quiet'});
    let previous;
    return subscribe(data => {
      const a = data.alerts;
      const unread = a.items.filter(r => !r.read).length;
      const minutes = Math.ceil(a.quiet / 60);
      const enabled = Object.keys(a.settings).filter(k => k !== 'chime' && a.settings[k]).length;
      get('alertMode').textContent = minutes ? '静音中 · 还剩 ' + minutes + ' 分钟'
        : enabled ? '已开启 ' + enabled + ' 类提醒' : '提醒类型均已关闭';
      get('alertDetail').textContent = minutes ? '继续记录新提醒，暂停横幅、提示音与桌面通知。'
        : !data.online ? '相机未连接，暂时收不到新的看护数据。'
        : data.mode === 'demo' ? '演示模式 · 可测试应用内提醒、提示音和桌面通知。'
        : '新提醒会在各个页面显示。持续出现的同一情况只提醒一次。';
      get('quiet').textContent = minutes ? '恢复提醒' : '静音 15 分钟';
      get('alertCount').textContent = unread + ' 条未读';
      get('ackAll').disabled = !unread;
      for (const key of Object.keys(channels)) {
        const input = get('rule-' + key);
        const native = data.desktop?.available;
        input.checked = key === 'desktop' ? (native ? data.desktop.notify : desktop && canNotify()) : a.settings[key];
        input.disabled = key === 'desktop' && !native && !('Notification' in window);
        if (key === 'desktop') {
          input.previousElementSibling.lastElementChild.textContent = native ?
            '由 Windows 托盘发送，收起后也可提醒，隐藏具体内容' : channels.desktop[1];
        }
      }
      const signature = JSON.stringify(a.items);
      if (signature === previous) return;
      previous = signature;
      const history = BM.clear(get('alertHistory'));
      if (!a.items.length) {
        const empty = el('div', 'reminder-empty');
        empty.append(el('strong', null, '本次还没有提醒'), el('p', null, '可以发送一条测试提醒，检查通知方式。'));
        history.append(empty);
      }
      for (const row of a.items) {
        const line = el('div', 'reminder-row' + (row.read ? ' seen' : ''));
        const icon = el('span', 'reminder-icon lv' + row.level, row.level === 0 ? '✓' : row.level === 2 ? '!' : '·');
        const body = el('div');
        const reason = el('strong', null, row.title);
        const meta = el('small', null, stamp8(row.ts) + (row.previous_source ? ' · 之前的连接' : row.resolved ? ' · 已恢复' : '') +
          (row.silent ? ' · 静音时记录' : '') + (row.read ? ' · 已读' : ''));
        body.append(reason, meta);
        line.append(icon, body);
        if (row.kind !== 'test') {
          const system = row.group === 'system';
          const link = el('a', 'link', system ? '设备' : '看护');
          link.href = system ? '#/device' : '#/nursery';
          line.append(link);
        }
        if (!row.read) {
          const ack = el('button', 'btn small', '知道了');
          ack.onclick = () => setAlert({op:'ack', id:row.id});
          line.append(ack);
        }
        history.append(line);
      }
    });
  }

  function renderDevice(view) {
    view.innerHTML = `
      <section class="card device-intro">
        <div class="intro-main">
          <svg class="cam-icon" viewBox="0 0 100 100" aria-hidden="true">
            <ellipse cx="50" cy="88" rx="35" ry="6" fill="#568c76" opacity=".2"/>
            <path d="M43 64h14l2 13 14 4q7 6-4 7H31q-11-1-4-7l14-4z" fill="#fcf2df" stroke="#decdb0" stroke-width="2"/>
            <circle cx="24" cy="21" r="11" fill="#e7b37f"/><circle cx="76" cy="21" r="11" fill="#e7b37f"/>
            <rect x="13" y="14" width="74" height="57" rx="25" fill="#fffbf2" stroke="#decdb0" stroke-width="2"/>
            <rect x="23" y="22" width="54" height="41" rx="20" fill="#36564d"/>
            <circle cx="50" cy="42" r="15" fill="#172e2a" stroke="#668b80" stroke-width="2"/>
            <circle cx="50" cy="42" r="9" fill="#345d55"/><circle cx="46" cy="38" r="4" fill="#c3f2d9"/>
            <circle cx="70" cy="37" r="2" fill="#84dda3"/>
          </svg>
          <div><h2>松果 CAM <span class="pill" id="deviceState">连接中</span></h2>
            <div class="intro-detail" id="deviceAddress"></div><a class="link" href="#/system">连接设置与检查 ›</a></div>
        </div>
        <div class="device-metrics">
          <div><small>识别帧率</small><strong id="deviceFps">—</strong></div>
          <div><small>数据延迟</small><strong id="deviceAge">—</strong></div>
          <div><small>最近更新</small><strong id="deviceUpdated">—</strong></div>
        </div>
        <button class="btn ghost" id="refreshDevice">刷新状态</button>
      </section>
      <div class="device-layout">
        <section class="card">
          <div class="card-head"><h2>看护区域</h2><span id="boxSize" class="pill good">—</span>
            <button class="btn small ghost spacer" id="getStill" disabled>获取一帧实景</button></div>
          <div id="shiftCheck" hidden>
            <p class="hint">取景与之前不同，跟踪已暂停。请获取一帧实景，确认机位稳定、看护范围正确。若机位不对，请先移回原位。</p>
            <button class="btn primary small" id="confirmView" disabled>确认当前机位</button>
          </div>
          <div class="region-board">
            <canvas id="region" width="640" height="640" tabindex="0" aria-label="看护框，方向键移动，按住 Shift 用方向键调整右下角"></canvas>
            <span id="stillLabel">示意网格 · 未获取画面</span>
          </div>
          <p class="hint">拖动框内移动，拖四角缩放。方向键微调位置，按住 Shift 调整右下角。每边至少 80 像素。</p>
          <div class="action-line box-tools">
            <button class="btn small" id="centerBox" disabled>居中</button>
            <button class="btn small" id="fullBox" disabled>全画面</button>
            <button class="btn small ghost" id="resetBox" disabled>还原</button>
            <button class="btn primary spacer" id="saveBox" disabled>保存看护框</button>
          </div>
        </section>
        <div class="device-stack">
          <section class="card">
            <div class="card-head"><h2>事件录像</h2><span id="recordState" class="pill">读取中</span>
              <a class="link spacer" href="#/events">查看录像 ›</a></div>
            <div class="record-summary" id="recordSummary">正在读取相机状态…</div>
            <p class="device-copy">触发事件或手动标记时，相机会保存无声片段。关闭不删除已有录像，相机应用重启后默认关闭。</p>
            <div class="action-line">
              <button class="btn" id="toggleRecord" disabled>录像设置</button>
              <button class="btn primary" id="markRecord" disabled>手动标记</button>
            </div>
          </section>
          <section class="card">
            <div class="card-head"><h2>哭声提示</h2><span class="pill" id="micState">读取中</span>
              <a class="link spacer" href="#/alerts">提醒设置 ›</a></div>
            <div id="micError" class="device-warning" hidden></div>
            <p class="device-copy">请在相机触屏上开关哭声提示。CAM 0.3.12 起在相机本地用 AI 识别疑似哭声，旧版检测持续高音。可能误报或漏报。电脑听音需要在相机上另行授权。</p>
          </section>
          <section class="card">
            <div class="card-head"><h2>相机屏幕</h2><span class="pill plain">设备端设置</span></div>
            <p class="device-copy">亮度、自动熄屏和日夜模式请在相机上调整。顶栏主题只影响电脑界面。</p>
          </section>
        </div>
      </div>
      <dialog class="card device-dialog" id="confirmDevice" aria-labelledby="confirmTitle">
        <h2 id="confirmTitle"></h2><p id="confirmCopy"></p>
        <div class="action-line"><button class="btn spacer" id="cancelDevice" autofocus>取消</button>
        <button class="btn primary" id="applyDevice">确认</button></div>
      </dialog>`;
    const get = id => qs('#' + id, view);
    const canvas = get('region'), ctx = canvas.getContext('2d'), dialog = get('confirmDevice');
    let base, box, epoch, draft, drag, still, loading = false, busy = false, closed = false;
    const clamp = (n, min, max) => Math.min(max, Math.max(min, Math.round(n)));
    const same = (a, b) => String(a) === String(b);
    let stillTime = 0;
    const freshStill = () => still && Date.now()-stillTime < 30000;
    function draw() {
      ctx.clearRect(0,0,640,640);
      if (still) ctx.drawImage(still,0,0,640,640);
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = still ? '#ffffff50' : '#70a48a55';
      ctx.beginPath();
      for (let i=80; i<640; i+=80) {
        ctx.moveTo(i,0); ctx.lineTo(i,640); ctx.moveTo(0,i); ctx.lineTo(640,i);
      }
      ctx.stroke();
      ctx.setLineDash([9,9]);
      ctx.strokeStyle = still ? '#ffffff88' : '#569c83aa';
      ctx.beginPath(); ctx.moveTo(320,0); ctx.lineTo(320,640);
      ctx.moveTo(0,320); ctx.lineTo(640,320); ctx.stroke(); ctx.setLineDash([]);
      const dirty = box && !same(box,base);
      get('shiftCheck').hidden = !box || current?.view !== 'shift';
      get('confirmView').disabled = busy || dirty || !freshStill();
      get('confirmView').textContent = dirty ? '请先保存或还原看护框' :
        still && !freshStill() ? '请重新获取实景' : '确认当前机位';
      for (const id of ['centerBox','fullBox']) get(id).disabled = busy || !box;
      get('resetBox').disabled = get('saveBox').disabled = busy || !dirty;
      get('getStill').disabled = loading || !box || busy;
      get('getStill').textContent = loading ? '获取中…' : still ? '清除实景' : '获取一帧实景';
      get('boxSize').textContent = box ? (box[2]-box[0]) + ' × ' + (box[3]-box[1]) + (dirty ? ' · 未保存' : '') : '暂无数据';
      if (!box) return;
      const [l,t,r,b] = box;
      ctx.fillStyle = 'rgba(19,48,43,.25)';
      ctx.beginPath(); ctx.rect(0,0,640,640); ctx.rect(l,t,r-l,b-t); ctx.fill('evenodd');
      ctx.strokeStyle = still ? '#83ffce' : '#2b8468';
      ctx.lineWidth = 6; ctx.strokeRect(l,t,r-l,b-t);
      ctx.fillStyle = '#fffdf4';
      for (const x of [l,r]) for (const y of [t,b]) {
        ctx.beginPath(); ctx.arc(clamp(x,14,626),clamp(y,14,626),12,0,Math.PI*2); ctx.fill(); ctx.stroke();
      }
    }
    function adjust(initial, corner, dx, dy) {
      const [l,t,r,b] = initial;
      if (!corner) {
        dx = clamp(dx,-l,640-r); dy = clamp(dy,-t,640-b);
        box = [l+dx,t+dy,r+dx,b+dy];
      } else {
        const [x,y] = corner;
        box = initial.slice();
        box[x] = x === 0 ? clamp(l+dx,0,r-80) : clamp(r+dx,l+80,640);
        box[y] = y === 1 ? clamp(t+dy,0,b-80) : clamp(b+dy,t+80,640);
      }
      draw();
    }
    function point(e) {
      const rect = canvas.getBoundingClientRect();
      return [(e.clientX-rect.left)*640/rect.width, (e.clientY-rect.top)*640/rect.height];
    }
    canvas.onpointerdown = e => {
      if (!box || busy || drag || e.button !== 0) return;
      const [x,y] = point(e);
      const ix = [0,2].find(i => Math.abs(box[i]-x)<36);
      const iy = [1,3].find(i => Math.abs(box[i]-y)<36);
      const corner = ix != null && iy != null ? [ix,iy] : null;
      if (!corner && (x<box[0] || x>box[2] || y<box[1] || y>box[3])) return;
      canvas.setPointerCapture(e.pointerId);
      drag = {id:e.pointerId, x, y, corner, initial:box.slice()};
    };
    canvas.onpointermove = e => {
      if (!drag || drag.id !== e.pointerId || busy) return;
      const [x,y] = point(e);
      adjust(drag.initial, drag.corner, x-drag.x, y-drag.y);
    };
    canvas.onlostpointercapture = () => { drag = null; };
    canvas.onkeydown = e => {
      const d = {ArrowUp:[0,-1],ArrowDown:[0,1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key];
      if (!d || !box || busy) return;
      e.preventDefault();
      adjust(box, e.shiftKey ? [2,3] : null, ...d);
    };
    get('centerBox').onclick = () => adjust(box, null, (640-box[0]-box[2])/2, (640-box[1]-box[3])/2);
    get('fullBox').onclick = () => { box = [0,0,640,640]; draw(); };
    get('resetBox').onclick = () => { box = base.slice(); draw(); };
    function clearStill() {
      still = null;
      get('stillLabel').textContent = '示意网格 · 未获取画面';
    }
    get('getStill').onclick = async () => {
      if (still) { clearStill(); draw(); return; }
      const before = epoch;
      loading = true;
      draw();
      try {
        for (let n=0; n<4 && !closed && before === epoch; n++) {
          const frame = await api('/api/frame');
          if (frame.image) {
            const img = new Image();
            img.src = frame.image;
            await img.decode();
            if (closed || before !== epoch || !box) return;
            still = img;
            stillTime = Date.now();
            get('stillLabel').textContent = '静态画面 · ' + stamp8(frame.image_at).slice(-8);
            return;
          }
          await new Promise(resolve => setTimeout(resolve, 220));
        }
        if (!closed) toast('未获取到实景，请稍后再试。','err');
      } catch (err) { if (!closed) toast(err.message,'err'); }
      finally { loading = false; if (!closed) draw(); }
    };

    const prompts = {
      calibrate: ['确认当前取景？', '请确认相机已固定、镜头无遮挡且看护范围正确。相机将保留原框，以当前画面重新校准并重新匹配目标。','确认并重新校准'],
      roi: ['保存新的看护框？', '将替换相机上的看护区域并重新匹配目标。请确认宝宝的活动范围在框内。','确认保存'],
      on: ['开启事件录像？', '相机会把触发前后的无声画面保存到设备，最多保留 7 天。请确认已获得同意。','同意并开启'],
      off: ['关闭事件录像？', '关闭后不再生成新片段，已有录像保留。刚触发且未保存的片段可能丢失。','确认关闭'],
      mark: ['手动标记此刻？', '相机会尝试保存当前时刻前后的无声片段，稍后可到事件中心查看。','确认标记'],
    };
    function ask(op) {
      if (!current.online || busy) return;
      const [title, detail, action] = prompts[op === 'roi' && same(box,base) ? 'calibrate' : op];
      draft = {op, epoch, confirm:true, expected:op === 'roi' ? base.slice() : current.recording.enabled};
      if (op === 'roi') draft.box = box.slice();
      get('confirmTitle').textContent = title;
      get('confirmCopy').textContent = (current.mode === 'demo' ? '仅演示，不操作真实相机。' : '') + detail;
      get('applyDevice').textContent = action;
      dialog.showModal();
    }
    get('toggleRecord').onclick = () => ask(current.recording.enabled ? 'off' : 'on');
    get('markRecord').onclick = () => ask('mark');
    get('saveBox').onclick = () => ask('roi');
    get('confirmView').onclick = () => {
      if (current.view === 'shift' && freshStill() && same(box,base)) ask('roi');
    };
    get('cancelDevice').onclick = () => dialog.close();
    get('applyDevice').onclick = async () => {
      const body = draft;
      dialog.close();
      const calibrating = body.op === 'roi' && same(body.box,body.expected);
      if (calibrating && (!freshStill() || current.view !== 'shift')) {
        clearStill(); draw(); toast('请重新获取实景并核对机位。','err'); return;
      }
      busy = true;
      paint(current);
      try {
        await command('/api/device', body);
        if (calibrating) {
          clearStill();
          toast('相机正在重新匹配目标，请回看护台核对。');
          return;
        }
        toast(body.op === 'mark' ? '已发送标记，请稍后查看事件中心。' : '相机已确认设置。');
      } catch (err) { toast(err.message,'err'); poll(); }
      finally { busy = false; if (!closed) paint(current); }
    };
    get('refreshDevice').onclick = async () => {
      try { await command('/api/device', {op:'refresh'}); toast('正在重新读取相机状态…'); }
      catch (err) { toast(err.message,'err'); }
    };
    function pill(id, text, tone) {
      const node = get(id);
      node.textContent = text;
      node.className = 'pill ' + tone;
    }
    function paint(data) {
      const online = data.online;
      const demo = data.mode === 'demo';
      pill('deviceState', online ? demo ? '演示设备' : '在线' : data.connecting ? '连接中' : '离线', online ? 'good' : 'warn');
      get('deviceAddress').textContent = online ? (demo ? '所有更改仅用于演示' : data.host) + ' · 固件 ' + (data.version || '未知')
        : data.error || '正在连接松果 CAM…';
      get('deviceFps').textContent = online && data.fps != null ? data.fps + ' fps' : '—';
      get('deviceAge').textContent = online && data.age != null ? Math.max(0, Math.round(data.age*1000)) + ' ms' : '—';
      get('deviceUpdated').textContent = online && data.updated ? stamp8(data.updated).slice(-8) : '—';
      get('refreshDevice').textContent = online ? '刷新状态' : '重新连接';
      get('refreshDevice').disabled = busy || data.connecting;
      const rec = online && data.recording;
      pill('recordState', !rec ? '状态未知' : rec.error ? '保存异常' : rec.enabled ? '已开启' : '已关闭',
        rec?.error ? 'warn' : rec?.enabled ? 'good' : 'plain');
      const issues = {disk:'存储异常', jpeg:'编码异常', busy:'保存队列已满'};
      get('recordSummary').textContent = rec ? '相机上有 ' + rec.count + ' 段录像' +
        (rec.pending ? ' · ' + rec.pending + ' 段保存中' : '') + (rec.error ? ' · ' + (issues[rec.error] || '请检查相机') : '')
        : '暂时无法读取录像列表';
      get('toggleRecord').textContent = !rec ? '录像设置' : rec.enabled ? '关闭录像' : '开启录像';
      get('toggleRecord').disabled = busy || !rec || !!rec.pending;
      get('markRecord').disabled = busy || !rec?.enabled;
      const mic = {on:data.audio_model?'AI 本地识别中':'监听中',off:'已关闭',starting:'准备中',stopping:'关闭中',unavailable:'不可用'};
      pill('micState', online && mic[data.audio] || '状态未知', data.audio_error ? 'warn' : data.audio === 'on' ? 'good' : 'plain');
      get('micError').hidden = !online || !data.audio_error;
      get('micError').textContent = data.audio_error || '';
      const next = online && Array.isArray(data.roi) && data.roi.length === 4 ? data.roi : null;
      if (epoch !== data.epoch || !same(next,base)) {
        if (box && !same(box,base) && !busy) toast('相机状态已变化，已重新载入看护框。','err');
        if (dialog.open && (epoch !== data.epoch || draft.op === 'roi')) dialog.close();
        clearStill();
        epoch = data.epoch;
        base = next;
        box = base?.slice();
        drag = null;
      }
      if (dialog.open && (!online || (draft.op !== 'roi' && draft.expected !== rec?.enabled))) dialog.close();
      draw();
    }
    const unsubscribe = subscribe(paint);
    return () => { closed = true; still = null; unsubscribe(); };
  }

  BM.pages['/device'] = {render:renderDevice};
  BM.pages['/alerts'] = {render:renderAlerts};
})();
