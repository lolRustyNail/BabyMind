/* 事件中心：录像片段列表、抽帧回放、相机点位提醒与片段 AI 解读（本机 / 逐次确认的云端 MAP / 演示模拟）。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;
  const { el, clear, api, qs, stamp8, fullTime8 } = BM;

  const LEVEL_LABEL = { 0: '仅记录', 1: '普通提醒', 2: '重点提醒' };
  const AI_SHORT = {
    candidate: '疑似遮挡', visible: '口鼻可见', uncertain: '看不清', isolated: '单帧线索',
    incomplete: '未完成', error: '未完成', pending: '解读中…',
  };
  const AI_TITLE = {
    candidate: '相邻抽帧中有物体挡住口鼻视线的迹象，请到现场核对原片',
    visible: '模型认为抽取的六帧中口鼻可见，请核对原片',
    uncertain: '部分或全部画面无法判断，请人工核对',
    isolated: '有遮挡线索，但未形成相邻帧证据，请人工核对',
    incomplete: '复核未完成，请人工核对',
  };
  const AI_STATE = { U: '看不清', V: '似乎可见', B: '疑似遮挡', E: '未完成' };

  const EMPTY_SVG = '<svg viewBox="0 0 220 150" width="190" aria-hidden="true">' +
    '<rect x="26" y="22" width="168" height="106" rx="22" fill="#fbf3e6" stroke="#ecd8bd" stroke-width="2"/>' +
    '<circle cx="110" cy="75" r="30" fill="#f6dcbd"/>' +
    '<path d="M60 74l24-13 22 9 24-9 30 15" fill="none" stroke="#cfa67c" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>' +
    '<circle cx="110" cy="75" r="7" fill="#b9633f"/>' +
    '<path d="M56 12l12 14M164 12l-12 14" stroke="#e3c39f" stroke-width="5" stroke-linecap="round"/>' +
    '</svg>';

  const SKELETON = `
  <div id="eventsNotice" aria-live="polite"></div>
  <div class="events-grid">
    <article class="card clip-card">
      <div class="card-head">
        <h2>录像片段</h2>
        <span class="pill plain" id="clipState">读取中…</span>
        <span class="spacer"></span>
        <span class="muted" id="clipTotal"></span>
      </div>
      <div class="clip-filters" id="clipFilters" role="group" aria-label="筛选录像片段"></div>
      <div class="clip-search" id="clipSearchBox">
        <div class="clip-search-row">
          <input id="clipSearchInput" type="text" maxlength="80" placeholder="按画面找录像，如：红色苹果 / 手靠近脸颊" aria-label="按画面找录像">
          <button class="btn primary small" id="clipSearchBtn" type="button">查找</button>
          <button class="btn ghost small" id="clipSearchStop" type="button" hidden>停止</button>
        </div>
        <div class="clip-search-status muted" id="clipSearchStatus" aria-live="polite"></div>
      </div>
      <div class="clip-list" id="clipList"></div>
    </article>
    <article class="card player-card">
      <div class="card-head">
        <h2 id="clipTitle">片段详情与回放</h2>
        <span class="spacer"></span>
        <span class="muted" id="clipStamp"></span>
      </div>
      <div id="playerEmpty" class="player-empty">
        <div class="empty-state" id="playerEmptyInner"></div>
      </div>
      <div id="player" hidden>
        <div class="stage clip-stage" id="clipStage">
          <img id="clipImg" alt="录像抽帧画面" hidden>
          <span class="stage-badge" id="clipBadge"><i class="recdot"></i><span id="clipBadgeText"></span></span>
        </div>
        <div class="player-bar">
          <button class="btn primary small" id="playBtn" type="button">播放</button>
          <button class="btn ghost small" id="prevBtn" type="button" aria-label="上一帧">‹ 上一帧</button>
          <button class="btn ghost small" id="nextBtn" type="button" aria-label="下一帧">下一帧 ›</button>
          <button class="btn ghost small" id="zeroBtn" type="button">回到触发点</button>
          <input type="range" id="clipSeek" min="0" step="1" value="0" aria-label="回放进度">
          <span class="frame-info" id="frameInfo"></span>
        </div>
        <div class="frame-strip" id="frameStrip" aria-label="抽帧缩略图"></div>
        <div class="detail-panels">
          <section class="detail-box camera-box">
            <div class="detail-head"><h3>相机点位提醒</h3><span class="pill plain" id="cameraLevel">—</span></div>
            <div class="chips" id="cameraReasons"></div>
            <dl class="meta-list" id="clipMeta"></dl>
            <p class="hint">触发原因来自相机端规则（姿态、关键点与看护区域），属于候选提醒，请核对原片；与下方的 AI 复核分开显示、互不替代。</p>
          </section>
          <section class="detail-box ai-box" id="aiBox">
            <div class="detail-head"><h3>片段解读 · AI 复核</h3><span class="pill plain" id="aiPill">未解读</span></div>
            <div id="aiBody"></div>
          </section>
        </div>
      </div>
    </article>
  </div>
  <div class="grid-2 even">
    <article class="card">
      <div class="card-head">
        <h2>今日活动记录</h2>
        <span class="muted">设备事件计数</span>
        <span class="spacer"></span>
        <span class="muted" id="todayStamp"></span>
      </div>
      <div class="event-counts" id="todayCounts"></div>
      <p class="hint">计数来自相机端今天的事件表，只反映相机已经记录的候选事件，不代表医疗或发育评估。</p>
    </article>
    <article class="card">
      <div class="card-head"><h2>最近设备事件</h2><span class="spacer"></span><span class="muted" id="recentCount"></span></div>
      <div class="event-feed" id="recentFeed"></div>
      <p class="hint">最多显示相机保留的最近 80 条事件。更早已保存录像的触发原因，可在上方对应片段中查看。</p>
    </article>
  </div>`;

  function levelClass(level) { return level === 2 ? 'high' : level === 1 ? 'normal' : 'quiet'; }

  function offsetText(ms) {
    if (!ms) return '触发点 0.0 秒';
    return `${ms > 0 ? '+' : ''}${(ms / 1000).toFixed(1)} 秒`;
  }

  function shortOffset(ms) {
    if (!ms) return '触发';
    return `${ms > 0 ? '+' : ''}${(ms / 1000).toFixed(1)}s`;
  }

  function render(view, query) {
    view.innerHTML = SKELETON;
    let stopped = false;
    let pollTimer = 0;
    let aiTimer = 0;
    let searchTimer = 0;
    let previewTimer = 0;
    let playTimer = 0;
    let gen = 0;
    let data = null;
    let loadError = '';
    let filter = 'all';
    let selectedId = null;
    let clip = null;
    let frameIndex = 0;
    let playing = false;
    let stripFrames = [];
    let ai = { status: 'none', result: null, message: '' };
    let aiStatus = null;
    let aiStatusLoading = false;
    let wantedClip = query && query.get ? query.get('clip') : null;
    let searchBusy = false;

    function renderSearchState(state) {
      const box = qs('#clipSearchStatus');
      const btn = qs('#clipSearchBtn');
      const stopBtn = qs('#clipSearchStop');
      if (!box || !btn || !stopBtn) return;
      clear(box);
      if (!state || state.status === 'idle') {
        searchBusy = false;
        btn.disabled = false;
        stopBtn.hidden = true;
        box.className = 'clip-search-status muted';
        box.textContent = '本机检索最近最多 5 段录像，不上传云端。';
        return;
      }
      if (state.status === 'pending') {
        searchBusy = true;
        btn.disabled = true;
        stopBtn.hidden = false;
        box.className = 'clip-search-status pending';
        box.textContent = `正在查看第 ${state.checked || 0}/${state.total || 0} 段录像（${state.source || '本机'}）…`;
        return;
      }
      searchBusy = false;
      btn.disabled = false;
      stopBtn.hidden = true;
      if (state.status === 'done') {
        box.className = 'clip-search-status ok';
        const src = state.simulated ? '演示模拟' : (state.source || '本机模型');
        const head = el('strong', null, `已定位 · 第 ${state.frame || 1} 帧（${offsetText(state.offset || 0)}）`);
        box.append(head, document.createTextNode(` · ${src} · ${state.seconds || 0}s`));
        if (state.evidence) box.append(el('div', 'clip-search-evidence', state.evidence));
        return;
      }
      if (state.status === 'cancelled') {
        box.className = 'clip-search-status muted';
        box.textContent = state.message || '已停止检索。';
        return;
      }
      box.className = 'clip-search-status err';
      box.textContent = state.error || state.message || '未找到可靠匹配。';
    }

    async function pollSearch() {
      if (stopped) return;
      try {
        const res = await api('/api/events/search');
        if (stopped) return;
        renderSearchState(res);
        if (res.status === 'pending') {
          searchTimer = setTimeout(pollSearch, 900);
          return;
        }
        if (res.status === 'done' && res.id) {
          selectClip(res.id, Number.isFinite(res.offset) ? res.offset : 0);
        }
      } catch (err) {
        if (stopped) return;
        renderSearchState({ status: 'error', error: (err && err.message) || '检索状态读取失败。' });
      }
    }

    async function startSearch() {
      if (stopped || searchBusy) return;
      const input = qs('#clipSearchInput');
      const q = (input ? input.value : '').trim();
      if (!q) {
        renderSearchState({ status: 'error', error: '请先输入想查找的物品或姿态描述。' });
        if (input) input.focus();
        return;
      }
      clearTimeout(searchTimer);
      try {
        const clipIds = filteredClips().slice(0, 5).map((m) => m.id);
        const body = { query: q };
        if (clipIds.length) body.clipIds = clipIds;
        const res = await api('/api/events/search', body);
        if (stopped) return;
        if (res.status === 'busy') {
          renderSearchState({ status: 'error', error: res.message || '已有任务在运行，请稍后再试。' });
          return;
        }
        renderSearchState(res);
        if (res.status === 'pending') searchTimer = setTimeout(pollSearch, 600);
      } catch (err) {
        if (stopped) return;
        renderSearchState({ status: 'error', error: (err && err.message) || '无法启动检索，请稍后重试。' });
      }
    }

    async function stopSearch() {
      clearTimeout(searchTimer);
      try {
        const res = await api('/api/events/search/cancel', {});
        if (!stopped) renderSearchState(res);
      } catch (_) {
        if (!stopped) renderSearchState({ status: 'cancelled', message: '已请求停止检索。' });
      }
    }

    renderSearchState({ status: 'idle' });

    function showEmpty(title, text) {
      const box = qs('#playerEmptyInner');
      clear(box);
      box.innerHTML = EMPTY_SVG;
      box.append(el('strong', null, title));
      if (text) box.append(el('span', null, text));
    }
    showEmpty('选择一段录像片段', '左侧列出相机端保存的事件录像。每段包含触发前后的抽帧画面，无音频。');

    function triggerIndex() {
      if (!clip || !clip.frames || !clip.frames.length) return 0;
      let best = 0;
      clip.frames.forEach((f, i) => {
        if (Math.abs(f.offset) < Math.abs(clip.frames[best].offset)) best = i;
      });
      return best;
    }

    function jumpToOffset(ms) {
      if (!clip || !clip.frames.length) return;
      let best = 0;
      clip.frames.forEach((f, i) => {
        if (Math.abs(f.offset - ms) < Math.abs(clip.frames[best].offset - ms)) best = i;
      });
      pausePlayback();
      showFrame(best);
    }

    function showFrame(index) {
      if (!clip || !clip.frames || !clip.frames.length) return;
      frameIndex = Math.max(0, Math.min(clip.frames.length - 1, index));
      const frame = clip.frames[frameIndex];
      const img = qs('#clipImg');
      img.src = 'data:image/jpeg;base64,' + frame.jpeg;
      img.hidden = false;
      qs('#clipSeek').value = String(frameIndex);
      const isTrigger = frameIndex === triggerIndex();
      const badge = qs('#clipBadge');
      badge.classList.toggle('paused', !playing);
      qs('#clipBadgeText').textContent = `${playing ? '回放中' : '已暂停'} · 第 ${frameIndex + 1}/${clip.frames.length} 帧 · ${offsetText(frame.offset)}`;
      qs('#frameInfo').textContent = `第 ${frameIndex + 1}/${clip.frames.length} 帧 · ${offsetText(frame.offset)}${isTrigger ? '（触发点）' : ''}`;
      for (const btn of qs('#frameStrip').children) {
        btn.classList.toggle('active', Number(btn.dataset.frame) === frameIndex);
      }
      qs('#prevBtn').disabled = frameIndex === 0;
      qs('#nextBtn').disabled = frameIndex === clip.frames.length - 1;
      qs('#playBtn').textContent = playing ? '暂停' : '播放';
    }

    function pausePlayback() {
      clearTimeout(playTimer);
      const was = playing;
      playing = false;
      if (was && clip) showFrame(frameIndex);
    }

    function scheduleNext() {
      clearTimeout(playTimer);
      if (!playing || !clip) return;
      if (frameIndex + 1 >= clip.frames.length) { pausePlayback(); return; }
      const gap = clip.frames[frameIndex + 1].offset - clip.frames[frameIndex].offset;
      playTimer = setTimeout(() => {
        if (!playing || !clip || stopped) return;
        showFrame(frameIndex + 1);
        scheduleNext();
      }, Math.max(70, Math.min(1600, gap)));
    }

    function startPlayback() {
      if (!clip || clip.frames.length < 2) return;
      if (frameIndex >= clip.frames.length - 1) showFrame(0);
      playing = true;
      showFrame(frameIndex);
      scheduleNext();
    }

    function buildStrip() {
      const strip = qs('#frameStrip');
      clear(strip);
      const n = clip.frames.length;
      let indices;
      if (n <= 16) {
        indices = Array.from({ length: n }, (_, i) => i);
      } else {
        const set = new Set();
        for (let k = 0; k < 16; k += 1) set.add(Math.round(k * (n - 1) / 15));
        set.add(triggerIndex());
        indices = Array.from(set).sort((a, b) => a - b);
      }
      stripFrames = indices;
      const trig = triggerIndex();
      for (const i of indices) {
        const frame = clip.frames[i];
        const btn = el('button', 'frame-thumb' + (i === trig ? ' trigger' : ''));
        btn.type = 'button';
        btn.dataset.frame = String(i);
        btn.setAttribute('aria-label', `第 ${i + 1} 帧，${offsetText(frame.offset)}`);
        const img = new Image();
        img.src = 'data:image/jpeg;base64,' + frame.jpeg;
        img.alt = '';
        btn.append(img, el('span', null, shortOffset(frame.offset)));
        btn.addEventListener('click', () => { pausePlayback(); showFrame(i); });
        strip.append(btn);
      }
    }

    function renderMeta() {
      const level = qs('#cameraLevel'), chips = qs('#cameraReasons'), list = qs('#clipMeta');
      clear(chips);
      clear(list);
      if (!clip) return;
      level.className = 'pill ' + (clip.level === 2 ? 'warn' : 'plain');
      level.textContent = LEVEL_LABEL[clip.level] || '仅记录';
      const reasons = (clip.reasons && clip.reasons.length)
        ? clip.reasons
        : [{ label: (clip.labels && clip.labels.join('、')) || '其他事件', level: 0 }];
      for (const r of reasons) {
        const kind = r.level === 2 ? ' alert' : r.level === 1 ? ' warn' : '';
        chips.append(el('span', 'chip' + kind, r.label));
      }
      const rows = [
        ['时间', fullTime8(clip.ts)],
        ['时长', `${Math.max(0, (clip.duration_ms || 0) / 1000).toFixed(1)} 秒`],
        ['帧数', `${clip.frames.length} 帧`],
        ['触发点', '偏移 0 毫秒'],
        ['片段编号', clip.id],
      ];
      for (const [k, v] of rows) list.append(el('dt', null, k), el('dd', null, v));
    }

    function stopAiPoll() {
      clearTimeout(aiTimer);
      aiTimer = 0;
    }

    function stopPreviewTimer() {
      clearTimeout(previewTimer);
      previewTimer = 0;
    }

    function cancelPreviewQuietly(preview) {
      if (preview && preview.previewId) api('/api/ai/cancel', { previewId: preview.previewId }).catch(() => null);
    }

    function providerInfo() {
      const active = aiStatus && aiStatus.active ? aiStatus.active : 'local';
      const map = (aiStatus && aiStatus.map) || {};
      const scopes = (aiStatus && aiStatus.consent && aiStatus.consent.scopes) || [];
      const local = aiStatus && Array.isArray(aiStatus.providers)
        ? aiStatus.providers.find((p) => p.id === 'local') : null;
      const ready = active === 'map' && !!aiStatus.cloudEnabled && !!map.keyConfigured
        && scopes.includes('text') && scopes.includes('frames');
      return { active, ready, map, localAvailable: !!(local && local.available) };
    }

    function providerLabel(r) {
      if (r.simulated || r.provider === 'mock') return '演示模拟 · 非真实推理';
      if (r.provider === 'map') return '云端 MAP · ' + (r.model || '模型');
      if (r.provider === 'local') return '本机模型' + (r.model ? ' · ' + r.model : '');
      return '来源未标注';
    }

    function reasonText(code) {
      if (BM.ai && BM.ai.WHY && BM.ai.WHY[code]) return BM.ai.WHY[code];
      return {
        network: '网络连接失败', timeout: '云端超时', rate_limited: '请求较多',
        provider_error: '模型服务暂不可用', auth: '密钥无效或无权限', model_not_found: '模型不可用',
        invalid_response: '返回内容无法核对', too_large: '数据超出限制',
      }[code] || (code || '云端未完成');
    }

    async function loadAiStatus() {
      if (stopped || aiStatusLoading || aiStatus) return;
      aiStatusLoading = true;
      try {
        const res = await api('/api/ai/status');
        if (stopped) return;
        aiStatus = res;
        renderAI();
      } catch (err) {
        if (stopped || aiStatus) return;
        aiStatus = { active: 'local', _fallback: true };
        renderAI();
      } finally {
        aiStatusLoading = false;
      }
    }

    function setAiDone(result) {
      stopPreviewTimer();
      ai = { status: 'done', result: result || {} };
      renderAI();
      if (data && data.clips) {
        const item = data.clips.items.find((m) => m.id === selectedId);
        if (item) {
          item.ai = result && result.error ? 'error' : ((result && result.face && result.face.status) || 'done');
          renderList();
        }
      }
    }

    function startAiPoll(token) {
      stopAiPoll();
      const tick = async () => {
        if (stopped || token !== gen || !selectedId) return;
        try {
          const res = await api('/api/events/review?id=' + encodeURIComponent(selectedId));
          if (stopped || token !== gen) return;
          if (res.status === 'done') { setAiDone(res.result); return; }
          if (res.status === 'pending') {
            if (res.requestId && ai.status === 'pending' && !ai.requestId) ai.requestId = res.requestId;
            aiTimer = setTimeout(tick, 1500);
            return;
          }
          ai = {
            status: 'none', result: null,
            message: ai.cancelRequested ? '已停止本次解读，结果不会显示。' : '',
          };
          renderAI();
        } catch (err) {
          aiTimer = setTimeout(tick, 3000);
        }
      };
      aiTimer = setTimeout(tick, 1200);
    }

    function appendStartButton(label, ghost) {
      const btn = el('button', 'btn ' + (ghost ? 'ghost' : 'primary') + ' small ai-start', label);
      btn.type = 'button';
      btn.id = 'aiStartBtn';
      btn.addEventListener('click', startReview);
      qs('#aiBody').append(btn);
    }

    function appendSettingsLink(label) {
      const link = el('a', 'btn ghost small ai-settings-link', label || '前往 AI 与隐私');
      link.href = '#/ai';
      qs('#aiBody').append(link);
    }

    function appendCancelButton(label) {
      const btn = el('button', 'btn ghost small ai-cancel', label || '取消本次解读');
      btn.type = 'button';
      btn.id = 'aiCancelBtn';
      btn.addEventListener('click', cancelRunning);
      qs('#aiBody').append(btn);
    }

    function renderPreview(setPill) {
      const body = qs('#aiBody');
      clear(body);
      const p = ai.preview;
      if (!p) { ai = { status: 'none', result: null, message: '' }; renderAI(); return; }
      setPill('待确认', 'warn');
      const box = el('section', 'ai-preview');
      const head = el('div', 'ai-preview-head');
      const badge = el('span', 'pill warn', '');
      head.append(el('strong', null, '确认发送到 MAP 云端'), badge);
      box.append(head);
      const bytes = (BM.ai && BM.ai.bytes) ? BM.ai.bytes : ((n) => n + ' B');
      box.append(el('p', 'ai-preview-lead',
        `即将把 ${p.frames.length} 张抽帧（${bytes(p.imageBytes)}）和固定提示词发送到 ${p.destination}，模型 ${p.model}，请求体共 ${bytes(p.totalBytes)}。`));
      const strip = el('div', 'ai-preview-frames');
      for (const f of p.frames) {
        const fig = el('figure', 'ai-preview-frame');
        const img = new Image();
        img.src = 'data:image/jpeg;base64,' + f.jpeg;
        img.alt = `第 ${f.index} 帧抽帧预览`;
        fig.append(img, el('figcaption', null, `第 ${f.index} 帧 · ${offsetText(f.offset)} · ${f.width}×${f.height}`));
        strip.append(fig);
      }
      box.append(strip);
      const detail = el('details', 'ai-preview-detail');
      detail.append(el('summary', null, `查看固定提示词（${p.textChars} 字）`));
      detail.append(el('pre', null, p.text));
      box.append(detail);
      box.append(el('p', 'ai-preview-warn',
        '图片里可见的人脸、室内物品和叠加文字都会被云端模型看到；不发送录像、声音、照护记录、片段编号或设备信息。发送后无法撤回。'));
      if (providerInfo().localAvailable) {
        const label = el('label', 'ai-preview-fallback');
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.id = 'aiFallback';
        label.append(check, el('span', null, '若云端失败，允许改用本机模型重试一次（结果会标明来源）'));
        box.append(label);
      }
      const actions = el('div', 'ai-preview-actions');
      const confirm = el('button', 'btn primary small', '确认发送');
      confirm.type = 'button';
      confirm.id = 'aiConfirmBtn';
      confirm.addEventListener('click', confirmPreview);
      const cancel = el('button', 'btn ghost small', '取消发送');
      cancel.type = 'button';
      cancel.id = 'aiCancelPreviewBtn';
      cancel.addEventListener('click', () => dropPreview(true));
      actions.append(confirm, cancel);
      box.append(actions);
      body.append(box);
      const deadline = p.expiresAt || (Date.now() + 60000);
      const tick = () => {
        if (stopped || ai.status !== 'preview' || ai.preview !== p) return;
        const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        badge.textContent = left > 0 ? `${left} 秒内有效` : '预览已过期';
        if (left <= 0) {
          ai = { status: 'none', result: null, message: '预览已过期，请重新预览后再发送。' };
          renderAI();
          return;
        }
        previewTimer = setTimeout(tick, 500);
      };
      tick();
    }

    function renderAI() {
      const pill = qs('#aiPill');
      const setPill = (text, kind) => { pill.className = 'pill ' + (kind || 'plain'); pill.textContent = text; };
      if (clip && ai.status === 'preview') { renderPreview(setPill); return; }
      const body = qs('#aiBody');
      clear(body);
      if (!clip) return;
      const info = providerInfo();
      if (!aiStatus) loadAiStatus();
      if (ai.status === 'preparing') {
        setPill('准备中…', 'warn');
        body.append(el('p', 'ai-waiting', '正在本机抽取画面并生成预览，不会上传任何内容…'));
        return;
      }
      if (ai.status === 'pending') {
        setPill(ai.cancelRequested ? '正在停止…' : '解读中…', 'warn');
        const text = ai.cancelRequested ? '正在停止本次解读，结果不会显示…'
          : ai.pendingProvider === 'map'
            ? '已确认发送，正在等待 MAP 云端返回结果；可随时取消本次请求…'
            : ai.pendingProvider === 'mock'
              ? '正在生成演示模拟结果…'
              : '正在本机抽取六帧并解读口鼻，约需数秒到几十秒，请稍候…';
        body.append(el('p', 'ai-waiting', text));
        if (ai.requestId && !ai.cancelRequested) appendCancelButton();
        return;
      }
      if (ai.status === 'busy') {
        setPill('稍后再试', 'plain');
        if (ai.message) body.append(el('p', 'ai-hint', ai.message));
        appendStartButton('重新尝试');
        return;
      }
      if (ai.status === 'done') {
        const r = ai.result || {};
        if (r.error) {
          const cancelled = r.code === 'cancelled';
          setPill(cancelled ? '已停止' : '未完成', cancelled ? 'plain' : 'warn');
          body.append(el('p', 'ai-error', r.error));
          if (['cloud_disabled', 'consent_required', 'no_key', 'preview_required', 'preview_expired',
            'unsupported', 'auth', 'model_not_found', 'key_managed'].includes(r.code)) {
            appendSettingsLink('前往 AI 与隐私');
          }
          appendStartButton('重新解读');
          return;
        }
        const face = r.face || { status: 'incomplete', states: [], focus: null };
        const status = AI_TITLE[face.status] ? face.status : 'incomplete';
        const verdict = el('div', 'ai-verdict ' + (status === 'candidate' ? 'candidate' : 'calm'));
        verdict.append(el('strong', null, '口鼻复核：' + AI_TITLE[status]));
        verdict.append(el('p', null, 'AI 复核与相机点位提醒分开显示、互不替代。模型只看抽帧，可能误判或漏检；AI 看不清不代表相机误报，也不等于已确认遮挡。'));
        if (Array.isArray(face.states) && face.states.length && Array.isArray(r.offsets)) {
          const states = el('div', 'ai-states');
          face.states.forEach((code, j) => {
            const ms = r.offsets[j];
            if (ms == null) return;
            const b = el('button', 'ai-state' + (code === 'B' ? ' suspect' : ''), `${offsetText(ms)} · ${AI_STATE[code] || code}`);
            b.type = 'button';
            b.addEventListener('click', () => jumpToOffset(ms));
            states.append(b);
          });
          verdict.append(states);
        }
        body.append(verdict);
        setPill(AI_SHORT[status] || '已解读', status === 'candidate' ? 'warn' : 'good');
        const kind = (r.simulated || r.provider === 'mock') ? 'mock' : r.provider === 'map' ? 'cloud' : 'local';
        const source = el('div', 'ai-source');
        source.append(el('span', 'ai-source-tag ' + kind, providerLabel(r)));
        if (typeof r.latency_ms === 'number') source.append(el('span', 'ai-source-time', `用时 ${(r.latency_ms / 1000).toFixed(1)} 秒`));
        body.append(source);
        if (r.degraded) {
          body.append(el('p', 'ai-demo', `云端未完成（${reasonText(r.degraded_reason)}），已按你的选择改用本机模型重试；以上结果来源为本机模型。`));
        }
        if (r.simulated || r.provider === 'mock') {
          body.append(el('p', 'ai-demo', '演示模拟：以上为预设示例结果，不是真实 AI 推理。'));
        } else if (r.synthetic) {
          body.append(el('p', 'ai-demo', '演示素材：片段画面为合成内容，不是真实家庭画面；解读来自真实模型。'));
        }
        if (r.summary) body.append(el('p', 'ai-summary', r.summary));
        if (Array.isArray(r.notes) && r.notes.length) {
          const list = el('div', 'ai-notes');
          r.notes.forEach((note, j) => {
            const ms = r.offsets && r.offsets[j];
            if (ms == null) return;
            const b = el('button', 'ai-note' + (j === r.highlight ? ' highlight' : ''));
            b.type = 'button';
            b.append(el('span', 'ai-note-time', offsetText(ms)), el('span', 'ai-note-text', note));
            b.addEventListener('click', () => jumpToOffset(ms));
            list.append(b);
          });
          body.append(el('div', 'ai-subhead', '逐帧摘录 · 点击定位到对应画面'), list);
        }
        body.append(el('p', 'hint', '结果仅在本次会话显示，不保存到电脑或相机。'));
        if (info.active === 'map') appendStartButton('重新解读（需重新预览）', true);
        return;
      }
      setPill('未解读', 'plain');
      if (ai.message) body.append(el('p', 'ai-hint', ai.message));
      if (info.active === 'map') {
        if (!info.ready) {
          if (!ai.message) body.append(el('p', 'ai-hint', '云端解读尚未就绪：请先在「AI 与隐私」开启云端、授权固定提示词与片段抽帧，并配置 MAP 密钥。'));
          appendSettingsLink('前往 AI 与隐私');
          return;
        }
        appendStartButton('预览本次发送内容（MAP 云端）');
        body.append(el('p', 'hint', '先在本机查看将发送的抽帧和提示词，确认后才上传；每次确认只对当前片段有效。'));
        return;
      }
      if (info.active === 'mock') {
        appendStartButton('演示模拟解读（非真实推理）');
        body.append(el('p', 'hint', '演示模拟只展示预设结果，不会运行真实模型；切换方式请到「AI 与隐私」。'));
        return;
      }
      if (!ai.message) body.append(el('p', 'ai-hint', '还没有对这段录像做 AI 解读。'));
      appendStartButton('本机解读并复核口鼻');
      body.append(el('p', 'hint', '使用电脑本地 MiniCPM-V 抽取六帧做描述与口鼻复核，约需数秒到几十秒；结果只在本次会话显示，不保存到电脑或相机。'));
    }

    function applyReviewResponse(res, token, pendingProvider) {
      if (stopped || token !== gen) return;
      if (res.status === 'done') { setAiDone(res.result); return; }
      if (res.status === 'pending') {
        ai = { status: 'pending', result: null, message: '', requestId: res.requestId || '', pendingProvider: pendingProvider };
        renderAI();
        startAiPoll(token);
        return;
      }
      if (res.status === 'busy') {
        ai = { status: 'busy', result: null, message: res.message || '另一段录像正在解读，请稍后再试。' };
        renderAI();
        return;
      }
      ai = { status: 'none', result: null, message: '' };
      renderAI();
    }

    function reviewFailure(err) {
      return { status: 'done', result: { error: (err && err.message) || '解读请求失败，请稍后再试。', code: err && err.code } };
    }

    function dropPreview(notify) {
      const p = ai.preview;
      stopPreviewTimer();
      ai.preview = null;
      cancelPreviewQuietly(p);
      if (notify) {
        ai = { status: 'none', result: null, message: '已取消发送，未上传任何内容。' };
        renderAI();
      }
    }

    async function startPreview() {
      if (!selectedId || !clip || ai.status === 'pending' || ai.status === 'preparing') return;
      const id = selectedId, token = gen;
      stopPreviewTimer();
      ai = { status: 'preparing', result: null, message: '' };
      renderAI();
      try {
        const res = await api('/api/ai/preview', { id: id }, { timeout: 30000 });
        if (stopped || token !== gen) { cancelPreviewQuietly(res); return; }
        ai = { status: 'preview', preview: Object.assign({ expiresAt: Date.now() + (res.expiresIn || 60) * 1000 }, res) };
        renderAI();
      } catch (err) {
        if (stopped || token !== gen) return;
        const code = err && err.code;
        ai = {
          status: 'none', result: null, errorCode: code,
          message: ['cloud_disabled', 'consent_required', 'no_key', 'preview_required', 'preview_expired', 'unsupported'].includes(code)
            ? ((err && err.message) || '云端解读尚未就绪。') : ((err && err.message) || '生成预览失败，请稍后再试。'),
        };
        renderAI();
      }
    }

    async function confirmPreview() {
      if (!selectedId || !clip || ai.status !== 'preview' || !ai.preview) return;
      const id = selectedId, token = gen, previewId = ai.preview.previewId;
      const fallbackEl = qs('#aiFallback');
      const allowFallback = !!(fallbackEl && fallbackEl.checked);
      stopPreviewTimer();
      ai = { status: 'pending', result: null, message: '', requestId: '', pendingProvider: 'map' };
      renderAI();
      try {
        const res = await api('/api/events/review',
          { id: id, previewId: previewId, allowLocalFallback: allowFallback }, { timeout: 15000 });
        applyReviewResponse(res, token, 'map');
      } catch (err) {
        if (stopped || token !== gen) return;
        ai = reviewFailure(err);
        renderAI();
      }
    }

    async function cancelRunning() {
      const rid = ai.requestId;
      if (!rid || ai.status !== 'pending' || ai.cancelRequested) return;
      try {
        await api('/api/ai/cancel', { requestId: rid });
        if (ai.status === 'pending' && ai.requestId === rid) {
          ai.cancelRequested = true;
          renderAI();
        }
        BM.toast('已请求停止本次解读');
      } catch (err) {
        BM.toast((err && err.message) || '无法取消，请稍后再试。', 'err');
      }
    }

    async function startReview() {
      if (!selectedId || !clip || ai.status === 'pending' || ai.status === 'preparing') return;
      const info = providerInfo();
      if (info.active === 'map') { startPreview(); return; }
      const id = selectedId, token = gen, provider = info.active;
      stopPreviewTimer();
      ai = { status: 'pending', result: null, message: '', requestId: '', pendingProvider: provider };
      renderAI();
      try {
        const res = await api('/api/events/review', { id: id });
        applyReviewResponse(res, token, provider);
      } catch (err) {
        if (stopped || token !== gen) return;
        ai = reviewFailure(err);
        renderAI();
      }
    }

    function renderNotice() {
      const box = qs('#eventsNotice');
      clear(box);
      if (loadError) {
        box.append(BM.noticeBox('暂时无法读取事件数据', loadError + (data ? ' 当前显示上次读取的内容。' : '')));
        return;
      }
      if (!data) return;
      if (data.mode === 'demo') {
        box.append(BM.noticeBox('演示模式 · 模拟数据',
          '事件与录像片段为合成模拟内容，不会连接真实相机，也不含真实拍摄画面；解读来源以结果标注为准。', 'quiet'));
        return;
      }
      if (data.clips && !data.clips.enabled) {
        const notice = BM.noticeBox('事件录像未开启',
          '在设备管理或相机端开启后，新触发的片段才会保存在相机上。', 'quiet');
        const link = el('a', 'link', '前往设备管理 ›');
        link.href = '#/device';
        notice.lastElementChild.append(link);
        box.append(notice);
        return;
      }
      if (data.clips && data.clips.error) {
        box.append(BM.noticeBox('相机端录像保存异常', '相机报告录像保存异常，请检查相机存储空间与运行状态。'));
      }
    }

    function filteredClips() {
      const items = (data && data.clips && Array.isArray(data.clips.items)) ? data.clips.items : [];
      if (filter === 'today') return items.filter((m) => data && BM.dayStr8(m.ts) === data.today);
      if (filter === 'high') return items.filter((m) => m.level === 2);
      if (filter === 'normal') return items.filter((m) => m.level === 1);
      if (filter === 'quiet') return items.filter((m) => m.level === 0);
      return items;
    }

    function renderList() {
      const listBox = qs('#clipList'), filters = qs('#clipFilters'), total = qs('#clipTotal'), pill = qs('#clipState');
      clear(filters);
      clear(listBox);
      if (!data || !data.clips) {
        pill.className = 'pill plain';
        pill.textContent = '读取中…';
        total.textContent = '';
        listBox.append(el('div', 'mini-empty', loadError ? '暂时没有读取到录像片段。' : '正在读取录像片段…'));
        return;
      }
      const cl = data.clips;
      const items = Array.isArray(cl.items) ? cl.items : [];
      pill.className = 'pill ' + (cl.enabled ? 'good' : 'plain');
      pill.textContent = cl.pending ? `正在保存 ${cl.pending} 段` : cl.enabled ? '事件录像已开启' : '事件录像关闭';
      total.textContent = `${items.length} 段`;
      const todayCount = items.filter((m) => BM.dayStr8(m.ts) === data.today).length;
      const counts = {
        all: items.length,
        today: todayCount,
        high: items.filter((m) => m.level === 2).length,
        normal: items.filter((m) => m.level === 1).length,
        quiet: items.filter((m) => m.level === 0).length,
      };
      const defs = [['all', '全部'], ['today', '今天'], ['high', '重点提醒'], ['normal', '普通提醒'], ['quiet', '仅记录']];
      for (const [key, label] of defs) {
        const b = el('button', 'filter-chip' + (filter === key ? ' active' : ''), `${label} ${counts[key]}`);
        b.type = 'button';
        b.setAttribute('aria-pressed', String(filter === key));
        b.addEventListener('click', () => { filter = key; renderList(); });
        filters.append(b);
      }
      const visible = items.filter((m) => {
        if (filter === 'all') return true;
        if (filter === 'today') return BM.dayStr8(m.ts) === data.today;
        if (filter === 'high') return m.level === 2;
        if (filter === 'normal') return m.level === 1;
        return m.level === 0;
      });
      if (!visible.length) {
        const text = !cl.enabled ? '相机端还没有开启事件录像。'
          : !items.length ? '相机上还没有保存的录像片段。'
          : '当前筛选下没有录像片段。';
        listBox.append(el('div', 'mini-empty', text));
        return;
      }
      for (const m of visible) {
        const btn = el('button', 'clip-item level-' + m.level + (m.id === selectedId ? ' active' : ''));
        btn.type = 'button';
        const top = el('div', 'clip-top');
        top.append(el('span', 'clip-time', stamp8(m.ts)),
          el('span', 'level-tag ' + levelClass(m.level), LEVEL_LABEL[m.level] || '仅记录'));
        btn.append(top);
        btn.append(el('div', 'clip-labels', (m.labels && m.labels.length) ? m.labels.join(' · ') : '其他事件'));
        const sec = Math.max(0, ((m.last || 0) - (m.first || 0)) / 1000).toFixed(1);
        const sub = el('div', 'clip-sub', `${sec} 秒 · ${m.count || 0} 帧`);
        if (m.ai) {
          const kind = m.ai === 'candidate' ? ' suspect' : m.ai === 'pending' ? ' pending' : '';
          sub.append(document.createTextNode(' · '), el('span', 'ai-mini' + kind, 'AI 复核：' + (AI_SHORT[m.ai] || m.ai)));
        }
        btn.append(sub);
        btn.addEventListener('click', () => selectClip(m.id));
        listBox.append(btn);
      }
    }

    function renderToday() {
      const countsBox = qs('#todayCounts'), feed = qs('#recentFeed');
      clear(countsBox);
      clear(feed);
      qs('#todayStamp').textContent = data && data.today ? data.today : '';
      if (!data) {
        countsBox.append(el('div', 'mini-empty', loadError ? '暂时没有读取到活动计数。' : '正在读取今日活动记录…'));
        feed.append(el('div', 'mini-empty', loadError ? '暂时没有读取到设备事件。' : '正在读取最近设备事件…'));
        qs('#recentCount').textContent = '';
        return;
      }
      const counts = Array.isArray(data.today_counts) ? data.today_counts : [];
      if (!counts.length) {
        countsBox.append(el('div', 'mini-empty', '今天相机还没有记录活动事件。'));
      } else {
        for (const c of counts) {
          const box = el('div', 'event-count');
          box.append(el('b', null, String(c.count)), el('span', null, c.label));
          countsBox.append(box);
        }
      }
      const recent = Array.isArray(data.recent) ? data.recent : [];
      qs('#recentCount').textContent = `${recent.length} 条`;
      if (!recent.length) {
        feed.append(el('div', 'mini-empty', '相机还没有保留最近事件。'));
        return;
      }
      for (const r of recent) {
        const row = el('div', 'event-row' + (r.level === 2 ? ' high' : r.level === 1 ? ' normal' : ''));
        row.append(el('span', 'event-time', stamp8(r.ts)), el('span', 'event-name', r.label));
        if (r.level) row.append(el('span', 'event-lvl ' + levelClass(r.level), LEVEL_LABEL[r.level]));
        feed.append(row);
      }
    }

    function clearSelection(title, text) {
      gen += 1;
      pausePlayback();
      stopAiPoll();
      stopPreviewTimer();
      if (ai.preview) cancelPreviewQuietly(ai.preview);
      selectedId = null;
      clip = null;
      frameIndex = 0;
      ai = { status: 'none', result: null, message: '' };
      qs('#player').hidden = true;
      qs('#playerEmpty').hidden = false;
      qs('#clipTitle').textContent = '片段详情与回放';
      qs('#clipStamp').textContent = '';
      qs('#clipImg').removeAttribute('src');
      clear(qs('#frameStrip'));
      showEmpty(title || '选择一段录像片段', text || '左侧列出相机端保存的事件录像。每段包含触发前后的抽帧画面，无音频。');
    }

    async function selectClip(id, targetOffset = null) {
      if (stopped) return;
      gen += 1;
      const token = gen;
      pausePlayback();
      stopAiPoll();
      stopPreviewTimer();
      if (ai.preview) cancelPreviewQuietly(ai.preview);
      selectedId = id;
      clip = null;
      frameIndex = 0;
      ai = { status: 'none', result: null, message: '' };
      qs('#player').hidden = true;
      qs('#playerEmpty').hidden = false;
      showEmpty('正在读取录像片段…', '从相机端获取抽帧画面，只在本次会话显示，不保存到电脑。');
      const meta = data && data.clips ? data.clips.items.find((m) => m.id === id) : null;
      qs('#clipTitle').textContent = '片段详情与回放';
      qs('#clipStamp').textContent = meta ? fullTime8(meta.ts) : '';
      renderList();
      try {
        const results = await Promise.all([
          api('/api/events/clip?id=' + encodeURIComponent(id)),
          api('/api/events/review?id=' + encodeURIComponent(id)).catch(() => null),
        ]);
        if (stopped || token !== gen) return;
        clip = results[0];
        qs('#clipTitle').textContent = (clip.labels && clip.labels.length) ? clip.labels.join(' · ') : '录像片段';
        qs('#clipStamp').textContent = fullTime8(clip.ts);
        qs('#playerEmpty').hidden = true;
        qs('#player').hidden = false;
        const seek = qs('#clipSeek');
        seek.max = String(Math.max(0, clip.frames.length - 1));
        seek.value = '0';
        buildStrip();
        renderMeta();
        const resAi = results[1];
        if (resAi && resAi.status === 'done') ai = { status: 'done', result: resAi.result };
        else if (resAi && resAi.status === 'pending') { ai = { status: 'pending', result: null, message: '' }; startAiPoll(token); }
        else ai = { status: 'none', result: null, message: '' };
        if (targetOffset !== null && Number.isFinite(targetOffset)) jumpToOffset(targetOffset);
        else showFrame(triggerIndex());
        renderAI();
      } catch (err) {
        if (stopped || token !== gen) return;
        qs('#player').hidden = true;
        qs('#playerEmpty').hidden = false;
        showEmpty('录像读取失败', (err && err.message) || '录像片段可能已从相机移除，请刷新列表后重试。');
      }
    }

    function renderAll() {
      renderNotice();
      renderList();
      renderToday();
      if (!selectedId) {
        qs('#player').hidden = true;
        qs('#playerEmpty').hidden = false;
      }
    }

    let refreshing = false;
    async function refresh() {
      if (stopped || refreshing) return;
      refreshing = true;
      let delay = 8000;
      try {
        const res = await api('/api/events');
        if (stopped) return;
        loadError = '';
        data = res;
        BM.updateStatus(data);
        if (selectedId && !data.clips.items.some((m) => m.id === selectedId)) {
          clearSelection('录像已不在相机上', '选中的录像片段可能已过期或被相机清理，请从左侧重新选择。');
          BM.toast('选中的录像已从相机移除或过期。');
        }
        renderAll();
        if (wantedClip) {
          const want = wantedClip;
          wantedClip = null;
          if (data.clips.items.some((m) => m.id === want)) selectClip(want);
          else BM.toast('链接中的录像片段不在相机上。');
        }
      } catch (err) {
        if (stopped) return;
        loadError = (err && err.message) || '读取事件数据失败。';
        BM.updateStatus({
          mode: data && data.mode === 'demo' ? 'demo' : 'device',
          demo: !!(data && data.demo), online: false, connecting: false, error: loadError,
        });
        renderNotice();
        if (!data) renderAll();
        delay = 5000;
      } finally {
        refreshing = false;
        if (!stopped) pollTimer = setTimeout(refresh, delay);
      }
    }

    qs('#playBtn').addEventListener('click', () => {
      if (!clip) return;
      if (playing) pausePlayback();
      else startPlayback();
    });
    qs('#prevBtn').addEventListener('click', () => { pausePlayback(); showFrame(frameIndex - 1); });
    qs('#nextBtn').addEventListener('click', () => { pausePlayback(); showFrame(frameIndex + 1); });
    qs('#zeroBtn').addEventListener('click', () => {
      pausePlayback();
      if (clip) showFrame(triggerIndex());
    });
    qs('#clipSeek').addEventListener('input', (event) => {
      pausePlayback();
      showFrame(Number(event.target.value));
    });
    qs('#clipSearchBtn').addEventListener('click', startSearch);
    qs('#clipSearchStop').addEventListener('click', stopSearch);
    qs('#clipSearchInput').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        startSearch();
      }
    });

    refresh();
    return function cleanup() {
      stopped = true;
      gen += 1;
      clearTimeout(pollTimer);
      clearTimeout(aiTimer);
      clearTimeout(searchTimer);
      clearTimeout(previewTimer);
      clearTimeout(playTimer);
      if (ai.preview) cancelPreviewQuietly(ai.preview);
    };
  }

  BM.pages['/events'] = { render };
})();
