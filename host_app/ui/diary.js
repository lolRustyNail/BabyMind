/* 成长日记：按天只读汇总照护记录、看护活动统计、录像片段与片段解读摘录。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;
  const { el, clear, api, qs, weekday8, shiftDate, todayStr8, timeStr8, noticeBox } = BM;

  const MAX_AGE_DAYS = 369;
  const LEVEL_LABEL = { 0: '仅记录', 1: '普通提醒', 2: '重点提醒' };
  const AI_SHORT = {
    candidate: '疑似遮挡', visible: '口鼻可见', uncertain: '看不清', isolated: '单帧线索',
    incomplete: '未完成',
  };
  const FACE_STATUS = new Set(['candidate', 'visible', 'uncertain', 'isolated', 'incomplete']);

  const SVG_EMPTY = '<svg viewBox="0 0 160 120" width="140" aria-hidden="true">'
    + '<rect x="24" y="20" width="112" height="78" rx="14" fill="#fbf3e6" stroke="#ecd8bd" stroke-width="2"/>'
    + '<path d="M80 26v68" stroke="#e6d2b8" stroke-width="2"/>'
    + '<path d="M40 42h26M40 54h22M40 66h26M94 42h24M94 54h18M94 66h24" stroke="#dcc7aa" stroke-width="4" stroke-linecap="round"/>'
    + '<path d="M44 98h72" stroke="#ecd8bd" stroke-width="3" stroke-linecap="round"/>'
    + '<path d="M120 8q0 7 7 7-7 0-7 7 0-7-7-7 7 0 7-7" fill="#f4b47a"/>'
    + '</svg>';

  const SKELETON = `
  <div class="card diary-top">
    <div class="date-nav diary-date-nav" role="group" aria-label="选择日期">
      <button class="btn ghost small icon-btn" type="button" id="diaryPrev" aria-label="前一天">‹</button>
      <input type="date" id="diaryDate" aria-label="成长日记日期">
      <button class="btn ghost small icon-btn" type="button" id="diaryNext" aria-label="后一天">›</button>
      <button class="btn ghost small" type="button" id="diaryToday">回到今天</button>
    </div>
    <div class="diary-day-label">
      <strong id="diaryDayLabel">—</strong>
      <span class="pill good" id="diaryTodayPill" hidden>今天</span>
    </div>
    <div class="diary-actions">
      <span class="pill plain" id="diaryBaby" hidden></span>
      <button class="btn primary small" type="button" id="diaryExport">导出这一天 Markdown</button>
    </div>
    <div class="diary-export-status" id="diaryExportStatus" role="status"></div>
  </div>
  <div id="diaryNotice" aria-live="polite"></div>
  <div id="diaryBody"></div>`;

  function validDate(text) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text || '')) return false;
    const parts = text.split('-').map(Number);
    const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    return !Number.isNaN(dt.getTime()) && dt.toISOString().slice(0, 10) === text;
  }

  function levelClass(level) { return level === 2 ? 'high' : level === 1 ? 'normal' : 'quiet'; }

  function fmtSec(value) {
    const sec = Math.max(0, Math.round(Number(value) || 0));
    if (sec < 60) return `${sec} 秒`;
    const hours = Math.floor(sec / 3600);
    const rest = sec % 3600;
    const mins = Math.floor(rest / 60);
    const secs = rest % 60;
    if (hours) return `${hours} 小时 ${mins} 分`;
    return secs ? `${mins} 分 ${secs} 秒` : `${mins} 分`;
  }

  function render(view, query) {
    view.innerHTML = SKELETON;
    let alive = true;
    let gen = 0;
    let busy = false;

    const today = todayStr8();
    const minDate = shiftDate(today, -MAX_AGE_DAYS);
    const dateInput = qs('#diaryDate');
    let date = (query && query.get('date')) || today;
    if (!validDate(date) || date > today || date < minDate) date = today;

    function updateControls() {
      const todayNow = todayStr8();
      const minNow = shiftDate(todayNow, -MAX_AGE_DAYS);
      dateInput.min = minNow;
      dateInput.max = todayNow;
      dateInput.value = date;
      qs('#diaryPrev').disabled = date <= minNow;
      qs('#diaryNext').disabled = date >= todayNow;
      qs('#diaryToday').disabled = date === todayNow;
      qs('#diaryDayLabel').textContent = `${date} ${weekday8(date)}`;
      qs('#diaryTodayPill').hidden = date !== todayNow;
    }

    function clearExportStatus() {
      const status = qs('#diaryExportStatus');
      status.textContent = '';
      status.className = 'diary-export-status';
    }

    function go(next) {
      const todayNow = todayStr8();
      const minNow = shiftDate(todayNow, -MAX_AGE_DAYS);
      if (!validDate(next)) next = todayNow;
      if (next > todayNow) next = todayNow;
      if (next < minNow) next = minNow;
      date = next;
      try {
        history.replaceState(null, '', location.pathname + location.search + '#/diary?date=' + encodeURIComponent(date));
      } catch (err) { /* ignore */ }
      clearExportStatus();
      updateControls();
      load();
    }

    function renderNotices(day) {
      const notice = qs('#diaryNotice');
      clear(notice);
      if (day.demo) {
        notice.append(noticeBox('演示模式',
          '当前使用合成模拟数据：日记中的照护记录、活动统计与录像片段均为演示样例，不代表真实记录。', 'quiet'));
      }
      if (!day.care_supported) {
        notice.append(noticeBox('照护记录不可用',
          (day.care_hint || '相机固件需要升级到 0.3.2 才能读取照护记录。') + ' 本页仍会汇总看护统计与录像片段。', 'quiet'));
      }
      if (day.clips_error) {
        notice.append(noticeBox('录像片段读取不完整', day.clips_error + ' 其他内容仍可正常查看。'));
      }
    }

    function storyCard(day) {
      const card = el('article', 'card diary-story-card');
      const head = el('div', 'card-head');
      const pill = el('span', 'pill ' + (day.demo ? 'warn' : 'plain'),
        day.demo ? '演示模式 · 合成数据' : '只读汇总 · 来自相机');
      head.append(el('h2', null, `${day.date} ${day.weekday} · 成长日记`), el('span', 'spacer'), pill);
      const story = el('div', 'diary-story');
      for (const text of day.narrative || []) story.append(el('p', 'diary-p', text));
      const stamp = day.generated_at ? timeStr8(day.generated_at) : '';
      const meta = el('div', 'diary-meta',
        (stamp ? `汇总于 ${stamp} · ` : '') + '东八区自然日 · 只在当前页面显示，不保存');
      const disclaimer = el('p', 'diary-disclaimer', day.disclaimer || '');
      card.append(head, story, meta, disclaimer);
      return card;
    }

    function careCard(day) {
      const records = (day.care && day.care.records) || [];
      const card = el('article', 'card diary-care-card');
      const head = el('div', 'card-head');
      head.append(el('h2', null, '照护记录'), el('span', 'spacer'),
        el('span', 'pill plain', day.care_supported ? `${records.length} 条` : '不可用'));
      card.append(head);
      if (!day.care_supported) {
        card.append(el('div', 'mini-empty', day.care_hint || '相机固件需要升级到 0.3.2 才能读取照护记录。'));
        return card;
      }
      if (!records.length) {
        const empty = el('div', 'mini-empty diary-empty-mini');
        empty.append(el('span', null, '这一天还没有在相机端录入照护记录。'));
        const link = el('button', 'btn ghost small', '前往记录页补充');
        link.type = 'button';
        link.addEventListener('click', () => { location.hash = '#/care?date=' + encodeURIComponent(day.date); });
        empty.append(link);
        card.append(empty);
        return card;
      }
      const list = el('div', 'timeline');
      for (const rec of records) {
        const row = el('div', 'rec k-' + (rec.kind || ''));
        const rail = el('div', 'rail');
        rail.append(el('i', 'rdot'));
        const main = el('div', 'rec-main');
        const title = el('div', 'rec-title');
        const info = BM.KIND[rec.kind];
        title.append(el('strong', 'rec-name', (info && info.name) || rec.kind || '记录'));
        if (rec.detail) title.append(el('span', 'rec-detail', rec.detail));
        main.append(title);
        row.append(el('time', 'rec-time', rec.time || timeStr8(rec.ts)), rail, main);
        list.append(row);
      }
      card.append(list);
      return card;
    }

    function clipsCard(day) {
      const clips = day.clips || [];
      const card = el('article', 'card diary-clips-card');
      const head = el('div', 'card-head');
      head.append(el('h2', null, '录像片段'), el('span', 'spacer'),
        el('span', 'pill plain', day.clips_error ? '读取不完整' : `${clips.length} 段`));
      card.append(head);
      if (!clips.length) {
        card.append(el('div', 'mini-empty',
          day.clips_error || '这一天没有仍保留在相机上的录像片段。事件录像仅保留最近 7 天、最多 80 段。'));
        return card;
      }
      const reviewed = new Set((day.excerpts || []).map((ex) => ex.id));
      const list = el('div', 'diary-clip-list');
      for (const clip of clips) {
        const btn = el('button', 'diary-clip level-' + (clip.level || 0));
        btn.type = 'button';
        const top = el('span', 'diary-clip-top');
        top.append(el('span', 'clip-time', clip.time),
          el('span', 'level-tag ' + levelClass(clip.level), LEVEL_LABEL[clip.level] || '仅记录'));
        btn.append(top,
          el('span', 'clip-labels', (clip.labels || []).join('、') || '未标注'),
          el('span', 'clip-sub', `${clip.duration_s} 秒 · ${clip.count} 帧 · 片段 ${clip.id}`));
        if (reviewed.has(clip.id)) btn.append(el('span', 'diary-clip-ai', '本次会话已做片段解读'));
        btn.addEventListener('click', () => {
          location.hash = '#/events?clip=' + encodeURIComponent(clip.id);
        });
        list.append(btn);
      }
      card.append(list);
      card.append(el('p', 'hint', '点选片段可到事件中心查看抽帧回放与AI 复核；片段 ID 与帧数由相机端提供。'));
      return card;
    }

    function activityCard(day) {
      const a = day.activity;
      const card = el('article', 'card diary-activity-card');
      const head = el('div', 'card-head');
      head.append(el('h2', null, '看护活动统计'), el('span', 'spacer'), el('span', 'pill plain', '近 7 天日统计'));
      card.append(head);
      if (!a) {
        card.append(el('div', 'mini-empty', '这一天没有可用的设备日统计。相机只提供近 7 天的日统计（事件计数、活动高峰与有效跟踪）。'));
      } else {
        const stats = Array.isArray(a.stats) ? a.stats : [];
        if (stats.length) {
          const counts = el('div', 'event-counts');
          for (const row of stats) {
            const box = el('div', 'event-count');
            box.append(el('b', null, String(row.count)), el('span', null, row.label));
            counts.append(box);
          }
          card.append(counts);
        } else {
          card.append(el('div', 'mini-empty', '这一天没有记录到活动事件。'));
        }
        const list = el('dl', 'meta-list diary-meta-list');
        const add = (label, value) => { list.append(el('dt', null, label), el('dd', null, value)); };
        if (stats.length) {
          add('活动段数', `${a.body} 段`);
          add('活动高峰', a.peak ? `${a.peak.label}（${a.peak.count} 段）` : '未记录');
        }
        add('有效跟踪', a.seconds ? fmtSec(a.seconds) : '未记录');
        if (a.focus_label) {
          add('设备端日报侧重', a.focus_label + (a.focus_stamp ? ` · ${timeStr8(a.focus_stamp)}` : ''));
        }
        card.append(list);
      }
      const recent = day.recent_events || [];
      if (recent.length) {
        card.append(el('div', 'ai-subhead', `这一天收到的最近设备事件 · ${recent.length} 条`));
        const feed = el('div', 'event-feed');
        for (const r of recent) {
          const row = el('div', 'event-row' + (r.level === 2 ? ' high' : r.level === 1 ? ' normal' : ''));
          row.append(el('span', 'event-time', r.time), el('span', 'event-name', r.label));
          if (r.level) row.append(el('span', 'event-lvl ' + levelClass(r.level), LEVEL_LABEL[r.level] || '仅记录'));
          feed.append(row);
        }
        card.append(feed);
      }
      if (a) {
        card.append(el('p', 'hint', '统计来自相机端近 7 天日报（按小时步长估算的活动段），漏检、跟踪中断或离线都可能影响结果。'));
      }
      return card;
    }

    function excerptsCard(day) {
      const excerpts = day.excerpts || [];
      const card = el('article', 'card diary-ai-card');
      const head = el('div', 'card-head');
      head.append(el('h2', null, '片段解读摘录'), el('span', 'spacer'), el('span', 'pill plain', '仅本次会话'));
      card.append(head);
      card.append(el('p', 'hint diary-ai-hint',
        '本次会话的片段摘录会临时显示在这里。主动导出 Markdown 日记时，文件会包含下方的摘录和来源。'));
      if (!excerpts.length) {
        const empty = el('div', 'mini-empty diary-empty-mini');
        empty.append(el('span', null, '这一天还没有片段解读摘录。'));
        const link = el('button', 'btn ghost small', '去事件中心做片段解读');
        link.type = 'button';
        link.addEventListener('click', () => { location.hash = '#/events'; });
        empty.append(link);
        card.append(empty);
        return card;
      }
      const list = el('div', 'diary-excerpt-list');
      for (const ex of excerpts) {
        const box = el('div', 'diary-excerpt');
        const top = el('div', 'diary-excerpt-head');
        const status = FACE_STATUS.has(ex.face_status) ? ex.face_status : 'incomplete';
        top.append(el('span', 'clip-time', `${ex.time} · 片段 ${ex.id}`),
          el('span', 'diary-face ' + status, AI_SHORT[status] || '未完成'));
        box.append(top);
        if (ex.labels && ex.labels.length) {
          box.append(el('div', 'diary-excerpt-labels', ex.labels.join('、')));
        }
        const notes = el('ul', 'diary-notes');
        for (const note of ex.notes || []) notes.append(el('li', null, note));
        box.append(notes);
        box.append(el('div', ex.simulated ? 'ai-demo' : 'hint', ex.simulated ? '演示模拟 · 非真实推理' : ex.source));
        const link = el('button', 'diary-clip-link', '查看录像片段 →');
        link.type = 'button';
        link.addEventListener('click', () => {
          location.hash = '#/events?clip=' + encodeURIComponent(ex.id);
        });
        box.append(link);
        list.append(box);
      }
      card.append(list);
      return card;
    }

    function renderDay(day) {
      const baby = qs('#diaryBaby');
      if (day.baby) {
        baby.textContent = `宝宝：${day.baby}`;
        baby.hidden = false;
      } else {
        baby.hidden = true;
      }
      const body = qs('#diaryBody');
      clear(body);
      if (day.empty) {
        const card = el('div', 'card diary-empty-card');
        const box = el('div', 'empty-state diary-empty');
        box.innerHTML = SVG_EMPTY;
        box.append(el('strong', null, '这一天还没有可汇总的记录'),
          el('span', null, '相机端没有这一天的照护记录、看护活动统计、录像片段或最近事件。可以换一天查看，或到记录页补录照护记录。'));
        const actions = el('div', 'diary-empty-actions');
        const care = el('button', 'btn primary small', '去记录页补录');
        care.type = 'button';
        care.addEventListener('click', () => { location.hash = '#/care?date=' + encodeURIComponent(day.date); });
        actions.append(care);
        const minNow = shiftDate(todayStr8(), -MAX_AGE_DAYS);
        if (day.date > minNow) {
          const prev = el('button', 'btn ghost small', '看前一天');
          prev.type = 'button';
          prev.addEventListener('click', () => go(shiftDate(day.date, -1)));
          actions.append(prev);
        }
        if (day.date < todayStr8()) {
          const next = el('button', 'btn ghost small', '看后一天');
          next.type = 'button';
          next.addEventListener('click', () => go(shiftDate(day.date, 1)));
          actions.append(next);
        }
        box.append(actions);
        card.append(box);
        body.append(card);
        return;
      }
      const grid = el('div', 'diary-grid');
      const main = el('div', 'diary-main');
      const side = el('aside', 'diary-side');
      main.append(storyCard(day), careCard(day), clipsCard(day));
      side.append(activityCard(day), excerptsCard(day));
      grid.append(main, side);
      body.append(grid);
    }

    function renderError(err) {
      const body = qs('#diaryBody');
      clear(body);
      const card = el('div', 'card');
      const box = el('div', 'empty-state diary-error');
      box.innerHTML = SVG_EMPTY;
      const message = (err && err.message) || '无法读取这一天的成长日记，请稍后再试。';
      box.append(el('strong', null, '这一天的成长日记暂时打不开'), el('span', null, message));
      const retry = el('button', 'btn ghost small', '重试');
      retry.type = 'button';
      retry.addEventListener('click', () => { load(); });
      box.append(retry);
      card.append(box);
      body.append(card);
    }

    async function load() {
      const my = ++gen;
      const body = qs('#diaryBody');
      clear(qs('#diaryNotice'));
      clear(body);
      const loading = el('div', 'card diary-loading');
      const stateBox = el('div', 'empty-state');
      stateBox.append(el('strong', null, '正在读取相机端记录…'),
        el('span', null, '已录入的照护记录、近 7 天日统计与仍保留的录像片段。'));
      loading.append(stateBox);
      body.append(loading);
      try {
        const day = await api('/api/diary?date=' + encodeURIComponent(date));
        if (!alive || my !== gen) return;
        renderNotices(day);
        renderDay(day);
      } catch (err) {
        if (!alive || my !== gen) return;
        renderError(err);
      }
    }

    async function refreshStatus() {
      try {
        const ov = await api('/api/overview');
        if (alive) BM.updateStatus(ov);
      } catch (err) { /* the diary request already carries the actionable error */ }
    }

    async function exportDay() {
      if (busy) return;
      const btn = qs('#diaryExport');
      const status = qs('#diaryExportStatus');
      busy = true;
      btn.disabled = true;
      btn.textContent = '正在汇总…';
      status.className = 'diary-export-status';
      status.textContent = `正在生成 ${date} 的成长日记 Markdown…`;
      const url = `/api/export?kind=diary&from=${encodeURIComponent(date)}&to=${encodeURIComponent(date)}`;
      try {
        const res = await BM.download(url, 45000);
        if (!alive) return;
        BM.saveBlob(res.blob, res.filename);
        status.className = 'diary-export-status ok';
        status.textContent = `已开始下载：${res.filename}`;
        BM.toast('已开始下载：' + res.filename);
      } catch (err) {
        if (!alive) return;
        const message = (err && err.message) || '导出失败，请稍后再试。';
        status.className = 'diary-export-status err';
        status.textContent = message;
        BM.toast(message, 'err');
      } finally {
        busy = false;
        if (alive) {
          btn.disabled = false;
          btn.textContent = '导出这一天 Markdown';
        }
      }
    }

    qs('#diaryPrev').addEventListener('click', () => go(shiftDate(date, -1)));
    qs('#diaryNext').addEventListener('click', () => go(shiftDate(date, 1)));
    qs('#diaryToday').addEventListener('click', () => go(todayStr8()));
    dateInput.addEventListener('change', (ev) => go(ev.target.value));
    qs('#diaryExport').addEventListener('click', exportDay);

    updateControls();
    refreshStatus();
    load();
    return function cleanup() { alive = false; gen += 1; };
  }

  BM.pages['/diary'] = { render };
})();
