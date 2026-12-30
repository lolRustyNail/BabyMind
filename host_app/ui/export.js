/* 导出：照护 CSV、事件 CSV、录像抽帧 ZIP、看护摘要 PDF。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;

  const ICON = {
    care: '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="16" height="18" rx="3"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>',
    events: '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5v5l3 2"/></svg>',
    clips: '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10 9.5v5l4.5-2.5z" fill="currentColor" stroke="none"/></svg>',
    summary: '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3.5h7l4 4v13H7a1.5 1.5 0 0 1-1.5-1.5V5A1.5 1.5 0 0 1 7 3.5Z"/><path d="M14 3.5v4h4M9 12.5h6M9 16h4.5"/></svg>',
    diary: '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H18a1 1 0 0 1 1 1v14H6.5A1.5 1.5 0 0 0 5 19.5z"/><path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19v-3"/><path d="M9 7.5h6M9 11h4"/></svg>',
  };

  const SKELETON = `
  <div id="exportNotice" aria-live="polite"></div>
  <article class="card export-range">
    <div class="card-head">
      <h2>导出范围</h2>
      <span class="spacer"></span>
      <span class="muted" id="exportBaby"></span>
    </div>
    <div class="export-range-row">
      <div class="range-presets" id="rangePresets" role="group" aria-label="快捷日期范围">
        <button class="filter-chip" type="button" data-days="0">今天</button>
        <button class="filter-chip" type="button" data-days="6">近 7 天</button>
        <button class="filter-chip" type="button" data-days="29">近 30 天</button>
      </div>
      <label class="field export-date"><span class="field-label">开始日期</span><input type="date" id="expFrom" aria-label="开始日期"></label>
      <span class="range-sep" aria-hidden="true">至</span>
      <label class="field export-date"><span class="field-label">结束日期</span><input type="date" id="expTo" aria-label="结束日期"></label>
    </div>
    <div class="form-error" id="rangeError" hidden></div>
    <p class="hint">按东八区自然日计算，最多 366 天且不能晚于今天。照护记录按当前宝宝导出；原始数据保存在松果 CAM，电脑只在下载时临时生成文件，不保留副本。</p>
  </article>

  <div class="export-heading"><h2>选择导出内容</h2><span class="muted">每项单独下载，由浏览器保存到你选择的位置</span></div>
  <div class="export-grid">
    <article class="card export-card" data-kind="care">
      <div class="export-icon i-care" id="icon-care"></div>
      <h2>照护记录 CSV</h2>
      <p class="export-desc">把所选范围内当前宝宝的喂奶、大小便、睡眠、体温、生长与用药记录导出为表格。</p>
      <ul class="export-points">
        <li>六列兼容 Tab5：日期、时间、类型、详情、时长(分)、奶量(ml)</li>
        <li>UTF-8 带 BOM，可直接用家庭日记的 Tab5 CSV 入口导入</li>
        <li>需要相机固件 0.3.2 及以上</li>
      </ul>
      <div class="export-foot">
        <button class="btn primary" type="button" id="btn-care">下载 CSV</button>
        <span class="export-status" id="st-care" role="status"></span>
      </div>
    </article>

    <article class="card export-card" data-kind="events">
      <div class="export-icon i-events" id="icon-events"></div>
      <h2>事件与提醒 CSV</h2>
      <p class="export-desc">导出所选范围内的设备事件计数明细与现存录像片段的触发原因清单。</p>
      <ul class="export-points">
        <li>列：日期、时间、来源、级别、类型、说明、录像ID</li>
        <li>来自相机最近事件（最多 80 条）与当前仍保留的录像片段</li>
        <li>更早的逐条事件设备暂不提供，已保存片段按触发点记录</li>
      </ul>
      <div class="export-foot">
        <button class="btn primary" type="button" id="btn-events">下载 CSV</button>
        <span class="export-status" id="st-events" role="status"></span>
      </div>
    </article>

    <article class="card export-card" data-kind="clips">
      <div class="export-icon i-clips" id="icon-clips"></div>
      <h2>录像抽帧 ZIP</h2>
      <p class="export-desc">把所选范围内相机上仍保留的录像片段打包，每段含抽帧图片、元数据与帧索引。</p>
      <ul class="export-points">
        <li>每段：meta.json、frames/frame-NNN.jpg、frames.csv 与说明.txt</li>
        <li>片段受相机保留策略限制（最多 80 段 / 512MB / 7 天）</li>
        <li>演示模式导出的是合成模拟画面，不含真实拍摄内容</li>
      </ul>
      <div class="export-foot">
        <button class="btn primary" type="button" id="btn-clips">下载 ZIP</button>
        <span class="export-status" id="st-clips" role="status"></span>
      </div>
    </article>

    <article class="card export-card" data-kind="diary">
      <div class="export-icon i-diary" id="icon-diary"></div>
      <h2>成长日记 Markdown</h2>
      <p class="export-desc">按天汇总照护记录、看护活动统计与录像片段，生成可留档、可分享的 Markdown 日记文档。</p>
      <ul class="export-points">
        <li>每天含叙述摘要、照护记录、活动统计、片段清单与本次会话的解读摘录与来源</li>
        <li>一次最多 31 天，适合按周导出；单日也可到成长日记页导出</li>
        <li>只读汇总相机端数据，不在电脑保存；演示模式会标明合成数据</li>
      </ul>
      <div class="export-foot">
        <button class="btn primary" type="button" id="btn-diary">下载 Markdown</button>
        <span class="export-status" id="st-diary" role="status"></span>
      </div>
    </article>

    <article class="card export-card" data-kind="summary">
      <div class="export-icon i-summary" id="icon-summary"></div>
      <h2>看护摘要 PDF</h2>
      <p class="export-desc">生成适合打印或留档的 A4 摘要：照护概览、每日明细、近 7 天看护统计与现存录像列表。</p>
      <ul class="export-points">
        <li>需要相机固件 0.3.2，并使用本机 Chrome 或 Edge 生成 PDF</li>
        <li>仅供家庭照护记录与沟通，不作为医疗诊断依据</li>
        <li>演示模式会标明合成模拟数据</li>
      </ul>
      <div class="export-foot">
        <button class="btn primary" type="button" id="btn-summary">下载 PDF</button>
        <span class="export-status" id="st-summary" role="status"></span>
      </div>
    </article>
  </div>`;

  const KINDS = {
    care: { busy: '正在生成照护记录 CSV…', timeout: 45000 },
    events: { busy: '正在生成事件与提醒 CSV…', timeout: 45000 },
    clips: { busy: '正在从相机读取片段并打包…', timeout: 120000 },
    summary: { busy: '正在生成 PDF，约需数秒…', timeout: 90000 },
    diary: { busy: '正在汇总成长日记…', timeout: 45000 },
  };

  function render(view, query) {
    view.innerHTML = SKELETON;
    let alive = true;
    const today = BM.todayStr8();
    const earliest = BM.shiftDate(today, -365);
    const fromInput = BM.qs('#expFrom'), toInput = BM.qs('#expTo');
    fromInput.min = earliest;
    fromInput.max = today;
    toInput.min = earliest;
    toInput.max = today;
    fromInput.value = BM.shiftDate(today, -6);
    toInput.value = today;
    const from = query?.get('from'), to = query?.get('to');
    if (from && to && from >= earliest && from <= to && to <= today &&
        [from,to].every(day => /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day)) && BM.shiftDate(day,0)===day)) {
      fromInput.value = from;
      toInput.value = to;
    }

    for (const kind of Object.keys(ICON)) {
      const box = BM.qs('#icon-' + kind);
      if (box) box.innerHTML = ICON[kind];
    }

    function range() {
      const from = fromInput.value, to = toInput.value;
      let error = '';
      if (!from || !to) error = '请选择开始日期和结束日期。';
      else if (from > to) error = '开始日期不能晚于结束日期。';
      else if (to > today) error = '结束日期不能晚于今天。';
      else if (from < earliest || Math.round((Date.parse(to) - Date.parse(from)) / 86400000) + 1 > 366) {
        error = '最多可导出 366 天，请缩小日期范围。';
      }
      const box = BM.qs('#rangeError');
      box.textContent = error;
      box.hidden = !error;
      const ok = !error;
      view.querySelectorAll('.export-card .btn').forEach((btn) => {
        if (!btn.dataset.busy) btn.disabled = !ok;
      });
      const span = ok ? Math.round((Date.parse(to) - Date.parse(from)) / 86400000) + 1 : 0;
      const diaryBtn = BM.qs('#btn-diary');
      const diaryStatus = BM.qs('#st-diary');
      if (diaryBtn && diaryStatus) {
        const tooLong = ok && span > 31;
        if (!diaryBtn.dataset.busy) diaryBtn.disabled = !ok || tooLong;
        if (tooLong) {
          diaryStatus.className = 'export-status err';
          diaryStatus.textContent = `成长日记单次最多 31 天（当前 ${span} 天），请缩小范围或到成长日记页按天导出`;
        } else if (diaryStatus.textContent.indexOf('成长日记单次最多') === 0) {
          diaryStatus.className = 'export-status';
          diaryStatus.textContent = '';
        }
      }
      const presets = view.querySelectorAll('#rangePresets .filter-chip');
      presets.forEach((chip) => {
        const days = Number(chip.dataset.days);
        const on = to === today && from === BM.shiftDate(today, -days);
        chip.classList.toggle('active', on);
        chip.setAttribute('aria-pressed', String(on));
      });
      return ok;
    }

    function setPreset(days) {
      toInput.value = today;
      fromInput.value = BM.shiftDate(today, -days);
      range();
    }

    view.querySelectorAll('#rangePresets .filter-chip').forEach((chip) => {
      chip.addEventListener('click', () => setPreset(Number(chip.dataset.days)));
    });
    fromInput.addEventListener('change', range);
    toInput.addEventListener('change', range);
    range();

    async function loadStatus() {
      const notice = BM.qs('#exportNotice');
      BM.clear(notice);
      try {
        const ov = await BM.api('/api/overview');
        if (!alive) return;
        BM.updateStatus(ov);
        const profiles = ov.care_today && ov.care_today.profiles;
        const active = profiles && profiles.active;
        const rows = profiles && Array.isArray(profiles.items) ? profiles.items : [];
        const current = rows.find((p) => p.id === active);
        const label = BM.qs('#exportBaby');
        if (ov.mode === 'demo') {
          label.textContent = '演示模式 · 模拟数据';
          notice.append(BM.noticeBox('演示模式',
            '当前使用合成模拟数据：导出内容均为演示样例，不会包含真实照护记录或真实画面。', 'quiet'));
          return;
        }
        if (!ov.online) {
          label.textContent = '相机离线';
          notice.append(BM.noticeBox('未连接到松果 CAM',
            (ov.connecting ? '正在连接相机，请稍后再试。' : (ov.error || '请确认相机已开机并打开宝宝看护应用。')) + ' 离线时无法导出。'));
          return;
        }
        label.textContent = current ? `当前宝宝：${current.name}` : (ov.care_supported ? '当前宝宝：—' : `固件 ${ov.version || '未知'}`);
        if (!ov.care_supported) {
          notice.append(BM.noticeBox('部分导出需要升级相机',
            (ov.care_hint || '相机固件需要升级到 0.3.2。') + ' 事件 CSV 与录像 ZIP 仍可使用（如果相机上有事件和录像片段）。', 'quiet'));
        }
      } catch (err) {
        if (!alive) return;
        BM.qs('#exportBaby').textContent = '';
        notice.append(BM.noticeBox('正在读取相机状态', (err && err.message) || '稍后可再次打开本页重试。'));
      }
    }

    async function downloadKind(kind, btn) {
      if (!alive || !range()) return;
      const card = btn.closest('.export-card');
      const status = BM.qs('#st-' + kind);
      const from = fromInput.value, to = toInput.value;
      const span = Math.round((Date.parse(to) - Date.parse(from)) / 86400000) + 1;
      if (kind === 'diary' && span > 31) {
        status.className = 'export-status err';
        status.textContent = '成长日记一次最多导出 31 天，请缩小日期范围。';
        BM.toast('成长日记一次最多 31 天，请缩小日期范围。', 'err');
        return;
      }
      btn.dataset.busy = '1';
      btn.disabled = true;
      card.classList.add('busy');
      status.className = 'export-status';
      status.textContent = KINDS[kind].busy;
      const url = `/api/export?kind=${encodeURIComponent(kind)}&from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`;
      try {
        const res = await BM.download(url, KINDS[kind].timeout);
        if (!alive) return;
        BM.saveBlob(res.blob, res.filename);
        status.className = 'export-status ok';
        status.textContent = `已开始下载：${res.filename}`;
        BM.toast('已开始下载：' + res.filename);
      } catch (err) {
        if (!alive) return;
        const message = (err && err.message) || '导出失败，请稍后再试。';
        status.className = 'export-status err';
        status.textContent = message;
        BM.toast(message, 'err');
      } finally {
        if (alive) {
          delete btn.dataset.busy;
          card.classList.remove('busy');
          range();
        }
      }
    }

    for (const kind of Object.keys(KINDS)) {
      const btn = BM.qs('#btn-' + kind);
      btn.addEventListener('click', () => downloadKind(kind, btn));
    }

    loadStatus();
    return function cleanup() { alive = false; };
  }

  BM.pages['/export'] = { render };
})();
