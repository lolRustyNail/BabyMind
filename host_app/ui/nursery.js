/* 看护台：实时画面、当前状态、设备健康、今日照护与近 7 天看护。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;
  const { el, clear, api, qs, timeStr8, dayStr8, fmtSeconds, weekday8, describeFeed } = BM;

  const FLAG_LABEL = {
    view: '画面不清', shift: '取景变化', hidden: '鼻眼点位丢失', nose: '鼻部点位不清', back: '疑似背对镜头',
    away: '目标持续不可见', edge: '靠近区域边缘', lift: '疑似抱起', near: '持续手近脸', sound: '声音提示',
    still: '长时间低活动', roll: '翻身候选', multi: '多人入镜', turns: '连续转头', burst: '持续强活动', cover: '疑似口鼻遮挡',
  };
  const ACTIVITY = { body: '活动段', head: '扭头', hand: '挥手', leg: '踢腿' };
  const VIEW_LABEL = { ok: '画面清晰', dark: '画面偏暗', flat: '画面对比度低', frozen: '画面疑似静止', shift: '取景位置变化', unknown: '画面状态未知' };
  const POSTURE_LABEL = { front: '正面朝向镜头', side: '侧身', back: '可能背对镜头', unknown: '朝向未知' };
  const TRACK_LABEL = {
    single: '已识别单个宝宝', retained: '多人中保持当前宝宝', acquiring: '正在匹配宝宝', outside: '宝宝在看护区域外', blocked: '跟踪暂停',
    empty: '画面中未见宝宝', ambiguous: '多人难以区分', unclear: '画面不清，无法跟踪', changed: '跟踪目标发生变化', waiting: '等待宝宝入镜',
  };
  const VIS_LABEL = { landmarks: '鼻眼点位可见', missing: '鼻眼点位缺失', hand_near: '手靠近脸部', unknown: '点位未知' };

  const SVG_OK = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="#286554" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 13l4 4L19 7"/></svg>';
  const SVG_WARN = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="#a8482a" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.5l8.5 15h-17L12 4.5z"/><path d="M12 10v4"/><circle cx="12" cy="16.8" r=".8" fill="#a8482a"/></svg>';
  const SVG_IDLE = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="#7c8a80" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><path d="M8.5 12h7"/></svg>';

  const ART_STAGE = '<svg viewBox="0 0 220 160" width="200" aria-hidden="true">'
    + '<ellipse cx="110" cy="142" rx="78" ry="10" fill="#b98a5d" opacity=".18"/>'
    + '<rect x="40" y="22" width="140" height="104" rx="32" fill="#fff8ec" stroke="#efd9bd" stroke-width="2"/>'
    + '<circle cx="110" cy="76" r="34" fill="#ffd3ae"/>'
    + '<path d="M82 62q7-17 28-17t28 17" fill="none" stroke="#e4a97d" stroke-width="5" stroke-linecap="round"/>'
    + '<circle cx="97" cy="78" r="3.6" fill="#5c4033"/><circle cx="123" cy="78" r="3.6" fill="#5c4033"/>'
    + '<path d="M102 90q8 7 16 0" fill="none" stroke="#5c4033" stroke-width="3.4" stroke-linecap="round"/>'
    + '<circle cx="88" cy="88" r="6" fill="#f6a48f" opacity=".55"/><circle cx="132" cy="88" r="6" fill="#f6a48f" opacity=".55"/>'
    + '<path d="M170 18q0 10 10 10-10 0-10 10 0-10-10-10 10 0 10-10" fill="#f4b47a"/>'
    + '<path d="M42 128q10-14 22-6" fill="none" stroke="#8fc3ae" stroke-width="4" stroke-linecap="round"/>'
    + '<path d="M154 132q10-14 22-6" fill="none" stroke="#8fc3ae" stroke-width="4" stroke-linecap="round"/>'
    + '</svg>';

  const SKELETON = `
  <div class="grid-2 watch-layout">
    <article class="card live-card" id="liveCard">
      <div class="card-head">
        <div class="watch-modes" role="group" aria-label="看护方式">
          <button type="button" id="poseMode" aria-pressed="true">3D 动作</button>
          <button type="button" id="imageMode" aria-pressed="false">实景画面</button>
        </div>
        <span class="spacer"></span>
        <label class="live-opt" id="rateWrap" hidden>
          <select id="liveRate" aria-label="画面刷新间隔">
            <option value="stream" disabled>连续视频</option>
            <option value="160">快速 · 0.16 秒</option>
            <option value="250" selected>流畅 · 0.25 秒</option>
            <option value="500">标准 · 0.5 秒</option>
            <option value="1000">每 1 秒</option>
            <option value="2000">每 2 秒</option>
            <option value="4000">省流 · 4 秒</option>
          </select>
        </label>
        <button class="btn ghost small" type="button" id="liveToggle" hidden>暂停画面</button>
        <button class="btn small" type="button" id="expandView" aria-pressed="false">放大</button>
      </div>
      <div class="stage" id="stage">
        <canvas id="avatar" width="800" height="800" aria-label="依据二维点位生成的宝宝动作示意" hidden></canvas>
        <img id="liveImg" alt="松果 CAM 实时画面" hidden>
        <canvas id="liveCanvas" width="640" height="640" class="live-overlay" aria-hidden="true" hidden></canvas>
        <div class="stage-empty" id="stageEmpty" hidden></div>
        <span class="watch-stream" id="streamStats" hidden></span>
        <span class="stage-badge" id="stageBadge" hidden><i class="recdot"></i><span id="stageBadgeText"></span></span>
      </div>
      <div class="pose-info" id="poseInfo">
        <strong id="poseLabel">等待相机连接</strong>
        <span id="pointCount"></span>
      </div>
      <div class="overlay-tools" hidden>
        <label class="live-opt live-check"><input type="checkbox" id="roiToggle">看护框</label>
        <label class="live-opt live-check"><input type="checkbox" id="gridToggle">网格</label>
        <label class="live-opt live-check"><input type="checkbox" id="skelToggle">骨骼</label>
        <span class="spacer"></span><span class="muted" id="roiSize"></span>
      </div>
      <p class="hint" id="liveHint"></p>
      <div id="watchVoice"></div>
    </article>
    <div class="watch-side">
      <article class="card status-card">
        <div class="card-head"><h2>当前状态</h2><span class="spacer"></span><span class="pill plain" id="statePill">等待中</span></div>
        <div class="status-big idle" id="statusBig"><span class="status-icon" id="statusIcon"></span><span id="statusText">正在读取相机状态…</span></div>
        <div class="chips" id="statusChips"></div>
        <dl class="status-list" id="statusList"></dl>
        <div class="watch-actions">
          <a class="link" id="regionLink" href="#/device">调整看护框与录像 ›</a>
          <a class="link" href="#/alerts">提醒设置 ›</a>
        </div>
        <div class="today-line" id="todayLine"></div>
      </article>
      <article class="card recent-card">
        <div class="card-head"><h2>最近录像</h2><span class="spacer"></span><a class="link" href="#/events">事件中心 ›</a></div>
        <div id="recentClips"></div>
      </article>
    </div>
  </div>
  <div class="health-grid watch-health" id="healthGrid"></div>
  <div class="grid-2 even">
    <article class="card">
      <div class="card-head"><h2>今日照护</h2><span class="spacer"></span><a class="link" href="#/report">看护日报 ›</a><a class="link" href="#/trends">趋势 ›</a><a class="link" href="#/care">记录 ›</a></div>
      <div id="careToday"></div>
    </article>
    <article class="card">
      <div class="card-head"><h2>近 7 天看护</h2><span class="spacer"></span><span class="muted">来自相机日统计</span></div>
      <div class="week-list" id="weekList"></div>
    </article>
  </div>`;

  const COCO_EDGES = [
    [0, 1], [0, 2], [1, 3], [2, 4],
    [5, 6], [5, 7], [7, 9], [6, 8], [8, 10],
    [5, 11], [6, 12], [11, 12],
    [11, 13], [13, 15], [12, 14], [14, 16],
  ];

  function drawOverlay(frame, options) {
    const canvas = qs('#liveCanvas');
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, 640, 640);
    canvas.hidden = !frame || !Object.values(options).some(Boolean);
    if (canvas.hidden) return;
    const { poses, roi } = frame;
    if (options.roi && Array.isArray(roi) && roi.length === 4) {
      const [x, y, r, b] = roi;
      ctx.fillStyle = 'rgba(13, 36, 35, .37)';
      ctx.beginPath();
      ctx.rect(0, 0, 640, 640);
      ctx.rect(x, y, r-x, b-y);
      ctx.fill('evenodd');
      ctx.strokeStyle = '#93ebce';
      ctx.lineWidth = 3;
      ctx.strokeRect(x+1.5, y+1.5, r-x-3, b-y-3);
    }
    if (options.grid) {
      ctx.strokeStyle = 'rgba(255,255,255,.68)';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      for (const k of [640/3, 1280/3]) {
        ctx.moveTo(0, k); ctx.lineTo(640, k);
        ctx.moveTo(k, 0); ctx.lineTo(k, 640);
      }
      ctx.stroke();
    }
    if (!options.skel || !Array.isArray(poses)) return;
    for (const pts of poses) {
      if (!Array.isArray(pts) || pts.length < 34) continue;
      const step = pts.length >= 51 ? 3 : 2;
      const pt = (i) => {
        const x = pts[i * step], y = pts[i * step + 1];
        const c = step === 3 ? pts[i * step + 2] : 1;
        return x >= 0 && x < 640 && y >= 0 && y < 640 && c > 0.2 ? [x, y] : null;
      };
      ctx.strokeStyle = 'rgba(72, 209, 160, 0.92)';
      ctx.lineWidth = 2.2;
      for (const [a, b] of COCO_EDGES) {
        const p1 = pt(a), p2 = pt(b);
        if (!p1 || !p2) continue;
        ctx.beginPath();
        ctx.moveTo(p1[0], p1[1]);
        ctx.lineTo(p2[0], p2[1]);
        ctx.stroke();
      }
      ctx.fillStyle = '#ffbe76';
      for (let i = 0; i < 17; i += 1) {
        const p = pt(i);
        if (!p) continue;
        ctx.beginPath();
        ctx.arc(p[0], p[1], 3.2, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  function renderRecent(data) {
    const list = qs('#recentClips');
    const clips = data && data.online && !data.clips_error && data.clips;
    const items = clips && data.recent_clips || [];
    const note = !clips ? (data && data.online ? '录像列表暂不可用' : '等待相机连接')
      : !items.length ? (clips.enabled ? '暂无录像，等待事件触发' : '暂无片段，可在设备管理中开启录像') : '';
    const key = note || JSON.stringify(items);
    if (list.dataset.content === key) return;
    list.dataset.content = key;
    clear(list);
    if (note) list.append(el('p', 'hint', note));
    for (const clip of items) {
      const link = el('a', 'watch-clip');
      link.href = '#/events?clip=' + encodeURIComponent(clip.id);
      const day = dayStr8(clip.ts);
      const stamp = (day === data.today ? '今天' : day.slice(5)) + ' ' + timeStr8(clip.ts);
      const title = el('span', 'clip-caption');
      title.append(el('b', null, clip.labels.join(' · ') || '其他事件'), el('small', null, stamp));
      const seconds = Math.max(0, (clip.last - clip.first) / 1000);
      link.append(el('i', 'clip-play'), title, el('small', null, seconds.toFixed(1) + ' 秒'));
      list.append(link);
    }
  }
  function renderHealth(data, grid) {
    clear(grid);
    const h = (data && data.health) || {};
    let onlineText = '—', onlineSub = '等待读取';
    if (data) {
      if (data.mode === 'demo') {
        onlineText = '演示';
        onlineSub = '模拟数据';
      } else if (data.online) {
        onlineText = '在线';
        onlineSub = data.host || '松果 CAM';
      } else {
        onlineText = data.connecting ? '连接中' : '离线';
        onlineSub = data.connecting ? '正在建立连接' : '等待重连';
      }
    }
    const tiles = [
      ['在线状态', onlineText, onlineSub],
      ['识别帧率', data && h.fps != null ? `${Math.round(h.fps * 10) / 10} FPS` : '—', '相机端姿态识别'],
      ['固件', data && data.version ? String(data.version).replace('-demo', '') : '—', data && data.mode === 'demo' ? '演示模拟' : '相机版本'],
      ['数据延迟', data && h.age != null ? `${Math.max(0, Math.round(h.age * 1000))} ms` : '—', h.thumbnail_ok === false ? '缩略图异常' : '最近一次读数'],
    ];
    for (const [label, value, sub] of tiles) {
      const box = el('div', 'health-tile');
      box.append(el('span', 'h-label', label), el('b', null, value), el('span', 'h-sub', sub));
      grid.append(box);
    }
  }

  function addChip(container, text, kind) {
    container.append(el('span', 'chip' + (kind ? ' ' + kind : ''), text));
  }

  function renderStatus(data) {
    const big = qs('#statusBig'), text = qs('#statusText'), icon = qs('#statusIcon');
    const chips = qs('#statusChips'), list = qs('#statusList'), grid = qs('#healthGrid');
    const todayLine = qs('#todayLine'), pill = qs('#statePill');
    clear(chips); clear(list); clear(todayLine);
    renderHealth(data, grid);
    qs('#regionLink').textContent = data?.online && data.state?.obs?.view === 'shift'
      ? '核对机位并重新校准 ›' : '调整看护框与录像 ›';
    if (!data || !data.online || !data.state) {
      const connecting = !data || data.connecting;
      big.className = 'status-big idle';
      icon.innerHTML = connecting ? SVG_IDLE : SVG_WARN;
      if (!data) text.textContent = '正在读取相机状态…';
      else if (data.mode === 'demo' && data.connecting) text.textContent = '正在准备演示数据…';
      else if (connecting) text.textContent = '正在连接松果 CAM…';
      else text.textContent = '未连接到松果 CAM';
      pill.className = 'pill ' + (connecting ? 'plain' : 'warn');
      pill.textContent = connecting ? '连接中' : '离线';
      if (data && !connecting && data.error) todayLine.textContent = data.error;
      return;
    }
    const st = data.state, obs = st.obs || {};
    const flags = Array.isArray(obs.flags) ? obs.flags.slice() : [];
    const reason = flags.find(k => ['hidden', 'nose', 'away', 'near', 'edge', 'back', 'still'].includes(k));
    const view = obs.view || 'unknown';
    let tone = 'good', headline = '宝宝在画面中', iconSvg = SVG_OK;
    if (st.age > 3 || (data.health && data.health.age > 3)) {
      tone = 'warn'; headline = '相机数据延迟，请核对设备'; iconSvg = SVG_WARN;
    } else if (flags.includes('sound')) {
      tone = 'warn'; headline = obs.audio_model ? 'AI 检出疑似哭声，请核对' : '检测到持续高音，请核对'; iconSvg = SVG_WARN;
    } else if (view === 'dark' || view === 'flat' || view === 'frozen') {
      tone = 'warn'; headline = '画面看不清，请检查相机'; iconSvg = SVG_WARN;
    } else if (view === 'shift') {
      tone = 'warn'; headline = '取景与之前不同，跟踪已暂停'; iconSvg = SVG_WARN;
    } else if (reason) {
      tone = 'warn'; headline = FLAG_LABEL[reason] + '，请核对'; iconSvg = SVG_WARN;
    } else if (st.people > 1) {
      tone = 'warn'; headline = '画面中有多人，请核对'; iconSvg = SVG_WARN;
    } else if (st.inside) {
      tone = 'good'; headline = '宝宝在画面中';
    } else if (obs.track === 'outside') {
      tone = 'warn'; headline = '宝宝可能在看护区域外'; iconSvg = SVG_WARN;
    } else {
      tone = 'idle'; headline = '画面里没有看到宝宝'; iconSvg = SVG_IDLE;
    }
    if (data.mode === 'demo') headline = '演示 · ' + headline;
    big.className = 'status-big ' + tone;
    icon.innerHTML = iconSvg;
    text.textContent = headline;
    pill.className = 'pill ' + (tone === 'good' ? 'good' : tone === 'warn' ? 'warn' : 'plain');
    pill.textContent = data.mode === 'demo' ? '演示数据' : '相机在线';

    const score = obs.score;
    const activity = score == null ? '暂未评估' : (score < 13 ? '安静' : score < 36 ? '轻微活动' : '活跃') + ` · ${Math.round(score)}`;
    const posture = obs.posture || 'unknown';
    if (posture !== 'unknown') addChip(chips, POSTURE_LABEL[posture] || posture, posture === 'front' ? 'good' : posture === 'back' ? 'warn' : '');
    if (score != null) addChip(chips, activity);
    addChip(chips, VIEW_LABEL[view] || '画面状态未知', view === 'ok' ? 'good' : 'warn');
    const vis = obs.visibility || 'unknown';
    if (vis !== 'unknown') addChip(chips, VIS_LABEL[vis] || vis, vis === 'landmarks' ? 'good' : vis === 'missing' || vis === 'hand_near' ? 'warn' : '');
    const seenFlags = new Set();
    for (const flag of flags) {
      if (seenFlags.has(flag) || (view === 'shift' && flag === 'shift')) continue;
      seenFlags.add(flag);
      const serious = flag === 'hidden' || flag === 'nose' || flag === 'away';
      addChip(chips, FLAG_LABEL[flag] || flag, serious ? 'alert' : 'warn');
    }
    if (!seenFlags.has('near') && Array.isArray(obs.near) && obs.near.length) {
      addChip(chips, '手靠近脸部', 'warn');
    }

    const mic = { off: '已关闭', on: '监听中', starting: '准备中', stopping: '关闭中', unavailable: '不可用' };
    const clips = !data.clips_error && data.clips;
    const recording = !clips ? '状态未知' : clips.error ? '保存异常 · 请检查相机'
      : clips.pending ? '正在保存 ' + clips.pending + ' 段' : clips.enabled ? '已开启' : '已关闭';
    const rows = [
      ['目标跟踪', view === 'shift' ? '请先核对机位' : (TRACK_LABEL[obs.track] || '暂未确认') + ' · ' + (st.people || 0) + ' 人入镜'],
      ['哭声提示', obs.audio_error || (obs.audio_model && obs.audio==='on' ? 'AI 本地识别中' : mic[obs.audio]) || '状态未知'],
      ['事件录像', recording],
    ];
    for (const [label, value] of rows) {
      list.append(el('dt', null, label), el('dd', null, value));
    }

    if (st.today) {
      const counts = el('div', 'daily-counts');
      for (const [key, label] of Object.entries(ACTIVITY)) {
        const column = el('span');
        column.append(el('b', null, st.today[key] || 0), '今日' + label);
        counts.append(column);
      }
      todayLine.append(counts);
    }
  }
  function renderCareToday(data) {
    const box = qs('#careToday');
    clear(box);
    const offline = !data || (data.mode !== 'demo' && !data.online);
    if (offline) {
      const connecting = !data || data.connecting;
      if (connecting) {
        box.append(BM.noticeBox(data && data.mode === 'demo' ? '正在准备演示数据…' : '正在连接相机…',
          '连接成功后会显示今天的喂奶、大小便、睡眠等记录。', 'quiet'));
      } else {
        box.append(BM.noticeBox('未连接到相机', (data && data.error) || '请确认相机已开机并打开宝宝看护应用。'));
      }
      const setup=el('a','link','打开连接引导 ›');
      setup.href='#/setup';
      box.append(setup);
      return;
    }
    const care = data.care_today;
    if (data.mode === 'demo' && !care) {
      box.append(BM.noticeBox('正在准备演示数据…', '稍等片刻就会显示今天的模拟照护记录。', 'quiet'));
      return;
    }
    if (data.care_supported && care && care.summary) {
      box.append(BM.careTiles(care.summary));
      const line = el('div', 'last-feed');
      const lf = care.last_feed;
      if (lf && lf.data) {
        const day = dayStr8(lf.ts) === data.today ? '今天' : `${Number(dayStr8(lf.ts).slice(5, 7))}月${Number(dayStr8(lf.ts).slice(8, 10))}日`;
        line.textContent = `最近喂奶 · ${day} ${timeStr8(lf.ts)} · ${describeFeed(lf.data)}`;
      } else {
        line.textContent = '今天还没有喂奶记录。';
      }
      box.append(line);
      return;
    }
    if (!data.care_supported) {
      box.append(BM.noticeBox('记录功能待相机升级',
        (data.care_hint || '升级相机固件到 0.3.2 后可用。') + ' 记录会保存在相机端，电脑不保存。'));
    } else if (data.care_error) {
      box.append(BM.noticeBox('暂时读不到今日照护', data.care_error.message || '稍后会自动重试。'));
    } else {
      box.append(BM.noticeBox('今日照护暂不可用', '稍后会自动重试。', 'quiet'));
    }
  }

  function renderWeek(data) {
    const box = qs('#weekList');
    clear(box);
    if (!data || (data.mode !== 'demo' && !data.online)) {
      box.append(el('div', 'mini-empty', data && data.connecting ? '正在连接相机，稍后显示日统计。' : '相机离线，暂时没有日统计。'));
      return;
    }
    const rows = Array.isArray(data.reports) ? data.reports : [];
    if (!rows.length) {
      box.append(el('div', 'mini-empty', '相机还没有可用的日统计。'));
      return;
    }
    for (const r of rows.slice(0, 7)) {
      const row = el('div', 'week-row');
      const dateText = String(r.date || '');
      const dt = el('div', 'week-date');
      const label = dateText.length === 10 ? `${Number(dateText.slice(5, 7))}月${Number(dateText.slice(8, 10))}日` : dateText;
      dt.append(el('span', null, label), el('small', null, (dateText === data.today ? '今天 · ' : '') + weekday8(dateText)));
      const body = el('div', 'week-body');
      const seconds = Math.max(0, Number(r.seconds) || 0);
      const top = el('div', 'week-top');
      top.append(el('span', 'week-cov', seconds ? `已记录 ${fmtSeconds(seconds)}` : '未记录到看护时长'));
      const progress = el('progress', 'appear');
      progress.max = 86400;
      progress.value = Math.min(86400, seconds);
      if (seconds) progress.setAttribute('aria-label', `${label} 看护时长 ${fmtSeconds(seconds)}`);
      else progress.setAttribute('aria-hidden', 'true');
      body.append(top, progress);
      const stats = r.stats && typeof r.stats === 'object' ? r.stats : {};
      const turns = (Number(stats.turnL) || 0) + (Number(stats.turnR) || 0);
      const near = (Number(stats.nearL) || 0) + (Number(stats.nearR) || 0);
      const bits = [];
      if (Number(stats.body)) bits.push(`活动 ${Number(stats.body)}`);
      if (turns) bits.push(`转头 ${turns}`);
      if (near) bits.push(`手近脸 ${near}`);
      if (Number(stats.multi)) bits.push(`多人 ${Number(stats.multi)}`);
      const statsLine = el('div', 'week-stats', bits.length ? bits.join(' · ') : (Object.keys(stats).length ? '仅有轻微活动记录' : '暂无活动记录'));
      body.append(statsLine);
      row.append(dt, body);
      box.append(row);
    }
  }

  function render(view) {
    view.innerHTML = SKELETON;
    const voice=BM.mountVoiceControls(qs('#watchVoice'),{compact:true});
    const img = qs('#liveImg'), empty = qs('#stageEmpty'), badge = qs('#stageBadge');
    const rate = qs('#liveRate'), pause = qs('#liveToggle'), expand = qs('#expandView');
    const canvas = qs('#avatar'), stage = qs('#stage');
    const avatar = BM.createAvatar(canvas);
    const poseMode = qs('#poseMode'), imageMode = qs('#imageMode');
    if (!avatar) poseMode.textContent = '骨骼动作';
    let motion = true, staleTimer, lastPainted;
    const continuity=BM.createPoseContinuity();
    const options = { roi: false, grid: false, skel: false };
    let closed = false, online = false, paused = false, frame = null;
    let pollTimer, frameTimer, generation = 0, failures = 0, deviceEpoch = null;
    let frameExpiry, frameTick, frameDeadline=0;
    let streamController, explicitRate='', poseInterval=110;
    const stats=qs('#streamStats'), arrivals=[];
    function resetStats() {
      arrivals.length=0;
      stats.textContent='';
      stats.hidden=true;
    }
    function displayed(now) {
      arrivals.push(now);
      while (arrivals.length>30 || arrivals[0]<now-5000) arrivals.shift();
      const elapsed=now-arrivals[0];
      if (elapsed<1000 || arrivals.length<3) return;
      const fps=(arrivals.length-1)*1000/elapsed;
      stats.textContent=(motion?'动作点位':'实景画面')+' · 电脑端更新 '+fps.toFixed(1)+' 次/秒';
      stats.hidden=false;
    }

    function loseSource(epoch) {
      if (Number.isInteger(epoch)) deviceEpoch=epoch;
      online=false;
      voice.connection(false);
      // Preserve an explicit image pause, but never preserve pixels or pose
      // from the former device. Wait for current overview before restarting.
      clearFrame();
      restart();
    }
    function currentMedia(data) {
      if (!Number.isInteger(data?.epoch)) return true;
      if (deviceEpoch===null) { deviceEpoch=data.epoch;return true; }
      if (data.epoch===deviceEpoch) return true;
      if (data.epoch>deviceEpoch) loseSource(data.epoch);
      return false;
    }
    function save(key, value) {
      try { sessionStorage.setItem('bm_live_' + key, String(value)); } catch (_) { /* optional */ }
    }
    try {
      const stored = sessionStorage.getItem('bm_live_rate');
      if (['stream','160','250','500','1000','2000','4000'].includes(stored)) explicitRate=rate.value=stored;
      for (const key of Object.keys(options)) options[key] = sessionStorage.getItem('bm_live_' + key) === '1';
    } catch (_) { /* session storage may be disabled */ }

    function paint() {
      if (motion) return;
      pause.textContent = paused ? '继续实时' : '暂停画面';
      img.hidden = badge.hidden = !frame;
      empty.hidden = !!frame;
      if (frame) {
        const state = paused ? '已暂停' : frame.demo ? '演示画面' : Number(rate.value)>=1000 ? '定时快照' : '实时';
        qs('#stageBadgeText').textContent = state + ' · ' + BM.stamp8(frame.image_at).slice(-8);
        badge.classList.toggle('paused', paused);
        const box = frame.roi;
        qs('#roiSize').textContent = !options.roi || !Array.isArray(box) ? ''
          : box.join() === '0,0,640,640' ? '全画面' : (box[2]-box[0]) + ' × ' + (box[3]-box[1]);
      } else {
        const text = !online ? '等待相机连接' : paused ? '画面已暂停'
          : failures >= 3 ? '画面暂不可用，正在重试' : '正在获取画面…';
        if (empty.textContent !== text) {
          empty.innerHTML = ART_STAGE;
          empty.append(el('strong', null, text));
        }
        qs('#roiSize').textContent = '';
      }
      drawOverlay(frame, options);
      qs('#liveHint').textContent = paused ? '仅暂停画面，相机状态和提醒仍会更新。'
        : options.skel && frame && !Array.isArray(frame.poses) ? '当前画面没有返回骨骼数据。'
        : options.roi ? '看护框跟随相机设置。请在松果 CAM 的「取景预览」调整区域。'
        : frame && frame.demo ? '演示画面由电脑合成，不连接相机。'
        : rate.value==='stream' ? '连续视频 · 在本机显示，切回 3D 即停止。'
        : '仅在当前页面显示快照，不保存到电脑。';
    }

    function clearFrame() {
      clearTimeout(frameExpiry);
      resetStats();
      frame = null;
      img.removeAttribute('src');
      paint();
    }

    // A stalled request or repeated camera tick cannot keep old pixels live.
    function armExpiry(token) {
      clearTimeout(frameExpiry);
      if (!frame || paused || motion || closed || token!==generation) return;
      const remaining=frameDeadline-performance.now();
      if (remaining>0) {
        frameExpiry=setTimeout(()=>armExpiry(token),Math.ceil(remaining));
        return;
      }
      failures=3;
      clearFrame();
    }

    const poseMessages = {
      stale: '动作数据延迟', unavailable: '相机未提供骨骼点', blocked: '画面不清，动作已暂停',
      shift: '跟踪已暂停，请到设备管理核对当前机位', dark: '画面过暗，请检查光线',
      frozen: '画面疑似冻结，动作已暂停', flat: '画面细节不足，动作已暂停',
      ambiguous: '多人入镜，等待确认目标', outside: '目标在看护区域外', changed: '跟踪目标已变化',
      acquiring: '正在确认目标', empty: '等待宝宝入镜', unclear: '暂时无法跟踪',
      offline: '等待相机连接', paused: '动作展示已暂停',
      network: '动作连接中断，正在重试', jitter: '点位变化过大，正在重新确认',
      waiting: '等待动作点位'
    };
    function clearPoseDisplay(message) {
      resetStats();
      if (avatar) avatar.stop();
      lastPainted=null;
      canvas.hidden = badge.hidden = qs('#liveCanvas').hidden = true;
      stage.classList.remove('pose-held');
      qs('#pointCount').textContent = '';
      empty.hidden = false;
      if (empty.textContent !== message) {
        clear(empty);
        empty.append(el('strong', null, message));
      }
    }

    function presentPose(view, token=generation) {
      if (token!==generation || !motion || closed) return;
      clearTimeout(staleTimer);
      const info=qs('#poseInfo'), label=qs('#poseLabel'), count=qs('#pointCount');
      info.dataset.state=view.mode;
      const reason=poseMessages[view.reason] || '等待有效点位';
      if (!view.display) {
        clearPoseDisplay(view.mode==='recovering' ? '正在确认连续有效点位…' : reason);
        label.textContent=view.mode==='recovering' ? '重新匹配动作' : '姿态未知';
        if (view.nextAt!==null) staleTimer=setTimeout(()=>presentPose(continuity.read(performance.now()),token),Math.max(1,view.nextAt-performance.now()));
        return;
      }

      const data=view.display, held=view.mode==='holding';
      if (held) {resetStats();avatar?.freeze();}
      if (!held && data!==lastPainted) {
        displayed(performance.now());
        if (avatar) avatar.update(data);
        else drawOverlay({poses:[data.raw.flatMap(v=>v || [-1,-1])]}, {skel:true});
        lastPainted=data;
      }
      canvas.hidden=!avatar;
      empty.hidden=true;
      badge.hidden=false;
      stage.classList.toggle('pose-held',held);
      badge.classList.toggle('paused',held || view.mode==='partial');
      qs('#stageBadgeText').textContent=held ? '短时保留 · 非实时'
        : view.mode==='partial' ? '部分跟踪 · 非安全判断'
        : data.demo ? '演示动作' : '仅点位 · 实景关闭';
      if (held) {
        label.textContent=reason+' · 保留上次姿态';
        count.textContent='非实时 · 等待新点位';
      } else {
        label.textContent=data.jitter ? '点位波动 · 正在核对'
          : data.partial ? '部分点位缺失'
          : data.recordedBack ? '疑似背对镜头'
          : data.retained ? '多人中保持跟踪' : '动作同步中';
        count.textContent=data.count+' / 17 个点位' +
          (data.confirmed!==data.count ? ' · 稳定 '+data.confirmed : '');
      }
      // Do not wait for the next request, which can hang. The deadline is
      // calculated from the actual last independent observation and never
      // extended by duplicate packets or repeated low-confidence samples.
      if (view.nextAt!==null) {
        staleTimer=setTimeout(()=>presentPose(continuity.read(performance.now()),token),
          Math.max(1,view.nextAt-performance.now()));
      }
    }

    function resetPose(why) {
      clearTimeout(staleTimer);
      continuity.reset(why);
      presentPose(continuity.read(performance.now()));
    }

    async function nextPose(token) {
      if (token !== generation || !online || document.hidden || BM.parked() || closed) return;
      const start = performance.now();
      let delay = poseInterval;
      try {
        const sample = await api('/api/pose', undefined, { timeout: 2200 });
        if (token !== generation) return;
        if (!currentMedia(sample)) {
          if (token===generation) frameTimer=setTimeout(()=>nextPose(token),260);
          return;
        }
        const now=performance.now();
        const view=continuity.push(sample,now,now-start);
        presentPose(view,token);
        // During a transient loss, keep polling at a modest rate so a pair
        // of valid samples can recover in the short memory window.
        if (sample.status !== 'ok') delay=view.mode==='holding' || view.mode==='recovering'?110:260;
      } catch (err) {
        if (token !== generation) return;
        if (err.code==='stale') { loseSource(null);return; }
        const hard=err.code==='offline' || err.code==='paused' || err.status===403;
        presentPose(continuity.interrupt(hard?(err.code==='paused'?'paused':'offline'):'network',
          performance.now(),hard),token);
        delay=hard?600:260;
      }
      frameTimer = setTimeout(() => nextPose(token), Math.max(12, delay - (performance.now() - start)));
    }

    async function nextFrame(token) {
      if (token !== generation || !online || paused || document.hidden || BM.parked() || closed) return;
      const start = performance.now();
      let delay = Number(rate.value);
      try {
        const next = await api('/api/frame', undefined, { timeout: 4800 });
        if (token !== generation) return;
        if (!currentMedia(next)) {
          if (token===generation) frameTimer=setTimeout(()=>nextFrame(token),260);
          return;
        }
        const ageMs=(next.age ?? 0)*1000;
        const duplicate=Number.isFinite(next.tick) && next.tick===frameTick;
        if (!next.image || !Number.isFinite(ageMs) || ageMs<0 || duplicate) {
          // The first request after an idle period starts JPEG production.
          if (!duplicate) failures++;
          delay = duplicate ? Math.max(100,delay/2) : failures < 3 ? 140 : 500;
        } else {
          const ready = new Image();
          ready.src = next.image;
          await ready.decode();
          if (token !== generation || !currentMedia(next)) return;
          const now=performance.now();
          if (now-start+ageMs>=1000) {
            failures=3;
            delay=300;
          } else {
            failures = 0;
            frame = next;
            frameTick=next.tick;
            frameDeadline=delay>=1000 ? now+delay+750 : start+1000-ageMs;
            img.src = next.image;
            paint();
            displayed(now);
            armExpiry(token);
          }
        }
      } catch (err) {
        if (token !== generation) return;
        if (err.code==='stale') { loseSource(null);return; }
        failures = 3;
        delay = 1500;
      }
      if (failures >= 3) clearFrame();
      frameTimer = setTimeout(() => nextFrame(token), Math.max(40, delay - (performance.now() - start)));
    }

    async function continuous(token) {
      if (!online || paused || document.hidden || BM.parked() || closed) return;
      const controller=streamController=new AbortController();
      let watchdog,latest,decoding=false,offset=Infinity;
      const watch=ms=>{clearTimeout(watchdog);watchdog=setTimeout(()=>controller.abort(),ms);};
      const active=()=>!closed && token===generation && !controller.signal.aborted;
      async function draw() {
        if (decoding) return;
        decoding=true;
        try {
          while(latest && active()) {
            const next=latest;latest=null;
            if(!currentMedia(next)) { controller.abort(); return; }
            const ready=new Image();
            ready.src=next.image;
            await ready.decode();
            if(!active() || !currentMedia(next)) return;
            const now=performance.now();
            const deadline=next.tick*1000+offset+1000;
            if(deadline<=now || next.tick===frameTick) continue;
            frame=next;frameTick=next.tick;frameDeadline=deadline;
            img.src=next.image;paint();displayed(now);armExpiry(token);
            watch(2700);
          }
        } catch(e) {controller.abort();}
        finally {decoding=false;}
      }
      try {
        watch(5000);
        const body=await api('/api/stream',undefined,{stream:true,signal:controller.signal});
        const reader=body.getReader(),decoder=new TextDecoder();
        let buf='';
        while (active()) {
          const {done,value}=await reader.read();
          if(done || !active()) break;
          buf+=decoder.decode(value,{stream:true});
          if(buf.length>3*1024*1024) throw Error();
          const lines=buf.split('\n');buf=lines.pop();
          for(const line of lines) {
            const item=JSON.parse(line);
            if(!Number.isFinite(item.tick) || !(item.age>=0 && item.age<1)) throw Error();
            offset=Math.min(offset,performance.now()-(item.tick+item.age)*1000);
            latest=item;
          }
          if(latest) draw();
        }
      } catch(e) { /* Fall back to authenticated stills after a dropped stream. */ }
      finally {clearTimeout(watchdog);controller.abort();}
      if (closed || token!==generation) return;
      rate.value='250';
      restart();
      qs('#liveHint').textContent='连续视频已中断，已切到 0.25 秒预览。可重新选择连续视频。';
    }

    function restart() {
      streamController?.abort();
      clearTimeout(frameTimer);
      clearTimeout(staleTimer);
      clearTimeout(frameExpiry);
      resetStats();
      frameTick=undefined;
      generation++;
      failures = 0;
      if (motion) {
        clearFrame();
        img.hidden = true;
        resetPose(!online?'offline':document.hidden || BM.parked()?'paused':'waiting');
        nextPose(generation);
        return;
      }
      if (!online || !paused) clearFrame();
      else paint();
      if(rate.value==='stream') continuous(generation);
      else nextFrame(generation);
    }

    function switchMode(usePose) {
      motion = usePose;
      stage.classList.toggle('pose-stage', motion);
      poseMode.setAttribute('aria-pressed', String(motion));
      imageMode.setAttribute('aria-pressed', String(!motion));
      qs('#rateWrap').hidden = pause.hidden = qs('.overlay-tools').hidden = motion;
      qs('#poseInfo').hidden = !motion;
      if (motion) {
        qs('#liveHint').textContent = avatar
          ? '二维点位动作示意：灰色肢体未确认，短时保留不代表实时。无法确认遮挡、呼吸或真实深度。'
          : '当前环境不支持 3D，显示已确认的二维点位。保留态并非实时，不会自动开启实景。';
      } else {
        continuity.reset();
        clearPoseDisplay('');
        paused = false;
      }
      restart();
    }
    poseMode.onclick = () => { if (!motion) switchMode(true); };
    imageMode.onclick = () => { if (motion) switchMode(false); };

    async function poll() {
      let data;
      try { data = await api('/api/overview'); }
      catch (err) { data = { online: false, error: err.message }; }
      if (closed) return;
      const epoch=Number.isInteger(data.epoch)?data.epoch:null;
      if (epoch!==null && deviceEpoch!==null && epoch<deviceEpoch) {
        pollTimer=setTimeout(poll,250);
        return;
      }
      const sourceChanged=epoch!==null && deviceEpoch!==null && epoch!==deviceEpoch;
      if (epoch!==null) deviceEpoch=epoch;
      if (sourceChanged) {
        voice.connection(false);
        clearFrame();
      }
      BM.updateStatus(data);
      if (sourceChanged || online !== !!data.online) {
        online = !!data.online;
        const [major,minor,patch]=String(data.version || '').split('.').map(Number);
        const demo=data.mode==='demo' || data.demo;
        const capable=demo || major>0 || (major===0 && (minor>3 || (minor===3 && patch>=12)));
        const compactPose=capable || (major===0 && minor===3 && patch===11);
        poseInterval=demo ? 66 : compactPose ? 76 : 110;
        rate.options[0].disabled=!capable;
        if(online) rate.value=capable && (explicitRate==='stream' || (!explicitRate && !demo)) ?
          'stream' : explicitRate && explicitRate!=='stream' ? explicitRate : '250';
        voice.connection(online);
        restart();
      }
      renderStatus(data);
      renderRecent(data);
      renderCareToday(data);
      renderWeek(data);
      pollTimer = setTimeout(poll, 2000);
    }

    for (const key of Object.keys(options)) {
      const input = qs('#' + key + 'Toggle');
      input.checked = options[key];
      input.onchange = () => {
        options[key] = input.checked;
        save(key, Number(input.checked));
        paint();
      };
    }
    rate.onchange = () => {
      explicitRate=rate.value;
      save('rate', rate.value);
      restart();
    };
    pause.onclick = () => {
      paused = !paused;
      restart();
    };
    const card = qs('#liveCard');
    function zoom(on) {
      card.classList.toggle('expanded', on);
      expand.setAttribute('aria-pressed', String(on));
      expand.textContent = on ? '还原' : '放大';
      document.body.classList.toggle('watch-expanded', on);
      for (const other of document.querySelectorAll('.side, .topbar, .watch-side, .watch-health, .grid-2.even')) {
        other.inert = on;
      }
    }
    expand.onclick = () => zoom(!card.classList.contains('expanded'));
    function escape(e) { if (e.key === 'Escape') zoom(false); }
    document.addEventListener('keydown', escape);
    document.addEventListener('visibilitychange', restart);
    document.addEventListener('desktopvisibility', restart);
    switchMode(true);
    renderStatus(null);
    renderRecent(null);
    renderCareToday(null);
    renderWeek(null);
    poll();
    return function cleanup() {
      closed = true;
      streamController?.abort();
      voice.dispose();
      generation++;
      clearTimeout(pollTimer);
      clearTimeout(frameTimer);
      clearTimeout(frameExpiry);
      clearTimeout(staleTimer);
      if (avatar) avatar.close();
      document.removeEventListener('keydown', escape);
      document.removeEventListener('visibilitychange', restart);
      document.removeEventListener('desktopvisibility', restart);
      zoom(false);
      img.removeAttribute('src');
      frame = null;
    };
  }
  BM.pages['/nursery'] = { render };
})();
