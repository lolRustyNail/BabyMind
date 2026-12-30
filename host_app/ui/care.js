/* 记录：喂奶 / 小便 / 大便 / 睡眠 / 体温 / 生长 / 用药，全部读写相机端 /care API。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;
  const {
    el, clear, api, qs, todayStr8, dayStr8, timeStr8, dtLocal8, parseLocal8, weekday8, shiftDate,
    fmtDuration, describeFeed, describeRecord, careTiles, noticeBox, KIND,
  } = BM;

  const KINDS = ['feed', 'pee', 'poop', 'sleep', 'temp', 'growth', 'med'];
  const MAX_AGE_DAYS = 369;

  const SVG_EMPTY = '<svg viewBox="0 0 120 100" aria-hidden="true">'
    + '<ellipse cx="60" cy="88" rx="42" ry="7" fill="#eadfcd"/>'
    + '<rect x="24" y="42" width="72" height="40" rx="14" fill="#fff7e9" stroke="#e6d4bb" stroke-width="2"/>'
    + '<path d="M24 53h72" stroke="#e6d4bb" stroke-width="2"/>'
    + '<path d="M40 42V32a20 12 0 0 1 40 0v10" fill="none" stroke="#d9a97c" stroke-width="5" stroke-linecap="round"/>'
    + '<circle cx="46" cy="70" r="3.4" fill="#ffd3ae"/><circle cx="60" cy="70" r="3.4" fill="#ffd3ae"/><circle cx="74" cy="70" r="3.4" fill="#ffd3ae"/>'
    + '<path d="M96 16q0 8 8 8-8 0-8 8 0-8-8-8 8 0 8-8" fill="#f4b47a"/>'
    + '</svg>';

  const SKELETON = `
  <div class="care-top card">
    <div class="date-nav" role="group" aria-label="选择日期">
      <button class="btn ghost small icon-btn" type="button" id="datePrev" aria-label="前一天">‹</button>
      <input type="date" id="dateInput" aria-label="记录日期">
      <button class="btn ghost small icon-btn" type="button" id="dateNext" aria-label="后一天">›</button>
      <button class="btn ghost small" type="button" id="dateToday">回到今天</button>
    </div>
    <div class="baby-box">
      <label class="baby-label" for="babySelect">宝宝</label>
      <select id="babySelect" aria-label="当前宝宝"></select>
      <button class="btn ghost small" type="button" id="profileBtn">宝宝档案</button>
    </div>
  </div>
  <div id="careNotice" hidden></div>
  <section class="card summary-card" id="summaryCard">
    <div class="card-head"><h2>这一天</h2><span class="spacer"></span><span class="muted" id="summaryDate"></span></div>
    <div id="summaryTiles"></div>
    <div class="last-feed" id="lastFeed"></div>
  </section>
  <div class="care-grid" id="careGrid">
    <article class="card form-card">
      <div class="card-head"><h2 id="formTitle">快速记录</h2><span class="spacer"></span><span class="muted" id="formMode"></span></div>
      <form id="careForm" novalidate autocomplete="off">
        <div class="kind-tabs" id="kindTabs" role="tablist" aria-label="记录类型"></div>
        <div class="form-grid" id="kindFields"></div>
        <div class="form-grid form-meta">
          <label class="field"><span class="field-label">时间</span><input type="datetime-local" id="fTs" required></label>
          <label class="field"><span class="field-label">备注</span><input type="text" id="fNote" maxlength="120" placeholder="可选，最多 120 字"></label>
        </div>
        <div class="form-error" id="formError" role="alert" hidden></div>
        <div class="form-actions">
          <button class="btn primary" type="submit" id="fSubmit">保存记录</button>
          <button class="btn ghost" type="button" id="fCancel" hidden>取消编辑</button>
          <span class="muted form-hint">记录保存在松果 CAM 上，电脑不保存。</span>
        </div>
      </form>
    </article>
    <article class="card timeline-card">
      <div class="card-head"><h2>这一天的记录</h2><span class="spacer"></span><span class="pill plain" id="recordCount">0 条</span></div>
      <div class="timeline" id="recordList"></div>
    </article>
  </div>
  <dialog id="profileDialog">
    <div class="dialog-body">
      <h2 id="profileTitle">宝宝档案</h2>
      <div class="form-grid">
        <label class="field full"><span class="field-label">称呼</span><input type="text" id="pName" maxlength="20" placeholder="例如：小米"></label>
        <label class="field"><span class="field-label">生日</span><input type="date" id="pBirthday"></label>
        <label class="field"><span class="field-label">性别</span><select id="pSex"><option value="">未设置</option><option value="boy">男孩</option><option value="girl">女孩</option></select></label>
      </div>
      <div class="form-error" id="pError" role="alert" hidden></div>
      <div class="form-actions">
        <button class="btn primary" type="button" id="pSave">保存</button>
        <button class="btn ghost" type="button" id="pNew">新建宝宝</button>
        <span class="spacer"></span>
        <button class="btn ghost" type="button" id="pCancel">关闭</button>
      </div>
    </div>
  </dialog>`;

  const S = {
    date: todayStr8(), data: null, error: null, kind: 'feed', feedMode: 'bottle',
    editing: null, gen: 0, timer: 0, stopped: true, busy: false, profileId: null,
  };

  // --- small form helpers ---
  function fieldBox(labelText, control, cls, tag) {
    const box = el(tag || 'label', 'field' + (cls ? ' ' + cls : ''));
    box.append(el('span', 'field-label', labelText), control);
    return box;
  }

  function selectEl(id, options, value) {
    const node = el('select');
    node.id = id;
    for (const [val, text] of options) {
      const opt = el('option', null, text);
      opt.value = val;
      if (val === value) opt.selected = true;
      node.append(opt);
    }
    return node;
  }

  function numberEl(id, attrs, value) {
    const node = el('input');
    node.type = 'number';
    node.id = id;
    Object.assign(node, attrs);
    if (value !== undefined && value !== null && value !== '') node.value = String(value);
    return node;
  }

  function textEl(id, attrs, value) {
    const node = el('input');
    node.type = 'text';
    node.id = id;
    Object.assign(node, attrs);
    if (value !== undefined && value !== null) node.value = String(value);
    return node;
  }

  function checkEl(id, text, checked, cls) {
    const box = el('label', 'check' + (cls ? ' ' + cls : ''));
    const input = el('input');
    input.type = 'checkbox';
    input.id = id;
    input.checked = !!checked;
    box.append(input, el('span', null, text));
    return box;
  }

  function defaultTs() {
    const now = Math.floor(Date.now() / 1000);
    const current = dtLocal8(now);
    if (S.date === todayStr8()) return current;
    return `${S.date}T${current.slice(11, 16)}`;
  }

  function resetFormForDate() {
    const ts = qs('#fTs'), note = qs('#fNote');
    if (!ts) return;
    ts.max = dtLocal8(Math.floor(Date.now() / 1000));
    ts.value = defaultTs();
    note.value = '';
    hideFormError();
  }

  function showFormError(message) {
    const box = qs('#formError');
    box.textContent = message;
    box.hidden = false;
  }

  function hideFormError() {
    const box = qs('#formError');
    if (box) { box.hidden = true; box.textContent = ''; }
  }

  function showProfileError(message) {
    const box = qs('#pError');
    box.textContent = message;
    box.hidden = false;
  }

  function hideProfileError() {
    const box = qs('#pError');
    if (box) { box.hidden = true; box.textContent = ''; }
  }

  function setBusy(busy) {
    S.busy = busy;
    const submit = qs('#fSubmit');
    if (submit) submit.disabled = busy;
    const save = qs('#pSave');
    if (save) save.disabled = busy;
  }

  // --- form rendering ---
  function buildTabs() {
    const tabs = qs('#kindTabs');
    clear(tabs);
    for (const kind of KINDS) {
      const btn = el('button', 'kind-tab k-' + kind + (kind === S.kind ? ' active' : ''));
      btn.type = 'button';
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', kind === S.kind ? 'true' : 'false');
      btn.dataset.kind = kind;
      btn.append(el('i', 'kdot'), el('span', null, KIND[kind].name));
      btn.addEventListener('click', () => {
        if (S.busy || S.kind === kind) return;
        S.kind = kind;
        if (S.editing) S.editing = null;
        syncEditingUi();
        buildTabs();
        renderFields();
        resetFormForDate();
      });
      tabs.append(btn);
    }
  }

  function renderFields(values) {
    const box = qs('#kindFields');
    clear(box);
    const v = values || {};
    const kind = S.kind;

    if (kind === 'feed') {
      const mode = v.mode === 'breast' ? 'breast' : (v.mode === 'bottle' ? 'bottle' : (S.feedMode || 'bottle'));
      S.feedMode = mode;
      const seg = el('div', 'seg');
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', '喂养方式');
      [['breast', '亲喂'], ['bottle', '瓶喂']].forEach(([val, text]) => {
        const b = el('button', val === mode ? 'active' : '', text);
        b.type = 'button';
        b.addEventListener('click', () => {
          if (S.busy || S.feedMode === val) return;
          const keep = readKindFields();
          S.feedMode = val;
          renderFields(Object.assign({}, keep, { mode: val }));
        });
        seg.append(b);
      });
      box.append(fieldBox('方式', seg, 'full', 'div'));
      if (mode === 'breast') {
        box.append(
          fieldBox('侧别', selectEl('fSide', [['left', '左侧'], ['right', '右侧'], ['both', '双侧']], v.side || 'both')),
          fieldBox('分钟', numberEl('fMinutes', { min: 1, max: 120, step: 1, required: true, placeholder: '1–120' }, v.minutes)),
        );
      } else {
        box.append(
          fieldBox('类型', selectEl('fType', [['breast', '母乳'], ['formula', '配方奶'], ['mixed', '混合']], v.type || 'formula')),
          fieldBox('奶量（ml）', numberEl('fMl', { min: 5, max: 400, step: 1, required: true, placeholder: '5–400' }, v.ml)),
        );
      }
      box.append(checkEl('fSpit', '吐奶', v.spit === true, 'full'));
      return;
    }

    if (kind === 'pee') {
      box.append(
        fieldBox('量', selectEl('fAmt', [['low', '量少'], ['mid', '中量'], ['high', '量大']], v.amt || 'mid')),
        checkEl('fLeak', '侧漏', v.leak === true, 'full'),
      );
      return;
    }

    if (kind === 'poop') {
      box.append(
        fieldBox('量', selectEl('fAmt', [['low', '量少'], ['mid', '中量'], ['high', '量大']], v.amt || 'mid')),
        fieldBox('颜色', selectEl('fColor', [['yellow', '黄色'], ['yellowgreen', '黄绿色'], ['green', '绿色'], ['brown', '棕色'], ['black', '黑色'], ['red', '红色'], ['white', '白色']], v.color || 'yellow')),
        fieldBox('性状', selectEl('fStool', [['watery', '水样'], ['paste', '糊状'], ['formed', '成形'], ['hard', '干硬'], ['loose', '稀便']], v.stool || 'paste')),
      );
      return;
    }

    if (kind === 'sleep') {
      const ongoing = v.ongoing === true;
      const minutes = numberEl('fMinutes', { min: 1, max: 1440, step: 1, required: !ongoing, placeholder: '1–1440' }, ongoing ? '' : (v.minutes != null ? v.minutes : 45));
      if (ongoing) minutes.disabled = true;
      const ongoingBox = checkEl('fOngoing', '正在睡（还没醒）', ongoing, 'full');
      ongoingBox.querySelector('input').addEventListener('change', (ev) => {
        minutes.disabled = ev.target.checked;
        minutes.required = !ev.target.checked;
        if (ev.target.checked) minutes.value = '';
        else if (!minutes.value) minutes.value = '45';
      });
      box.append(
        ongoingBox,
        fieldBox('分钟', minutes),
        fieldBox('位置', selectEl('fPlace', [['crib', '婴儿床'], ['bed', '大床'], ['stroller', '推车'], ['held', '抱着']], v.place || 'crib')),
      );
      return;
    }

    if (kind === 'temp') {
      box.append(
        fieldBox('体温（℃）', numberEl('fCelsius', { min: 34, max: 43, step: 0.1, required: true, placeholder: '34.0–43.0' }, v.celsius != null ? v.celsius : 36.7)),
        fieldBox('测量部位', selectEl('fMethod', [['axillary', '腋温'], ['ear', '耳温'], ['forehead', '额温'], ['rectal', '肛温']], v.method || 'axillary')),
      );
      return;
    }

    if (kind === 'growth') {
      box.append(
        fieldBox('体重（kg）', numberEl('fWeight', { min: 0.5, max: 40, step: 0.01, placeholder: '0.5–40，可只填一项' }, v.weight_kg)),
        fieldBox('身长（cm）', numberEl('fHeight', { min: 20, max: 150, step: 0.1, placeholder: '20–150，可只填一项' }, v.height_cm)),
      );
      return;
    }

    box.append(
      fieldBox('名称', textEl('fMedName', { maxlength: 40, required: true, placeholder: '例如：维生素D3' }, v.name || '')),
      fieldBox('剂量', textEl('fMedDose', { maxlength: 40, placeholder: '例如：1 滴（可选）' }, v.dose || '')),
    );
  }

  function readKindFields() {
    const val = (id) => { const n = qs('#' + id); return n ? n.value : ''; };
    const num = (id) => { const n = qs('#' + id); if (!n || n.value === '') return null; const x = Number(n.value); return Number.isFinite(x) ? x : NaN; };
    const checked = (id) => !!(qs('#' + id) && qs('#' + id).checked);
    switch (S.kind) {
      case 'feed':
        if (S.feedMode === 'breast') {
          return { mode: 'breast', side: val('fSide'), minutes: num('fMinutes'), spit: checked('fSpit') };
        }
        return { mode: 'bottle', type: val('fType'), ml: num('fMl'), spit: checked('fSpit') };
      case 'pee': return { amt: val('fAmt'), leak: checked('fLeak') };
      case 'poop': return { amt: val('fAmt'), color: val('fColor'), stool: val('fStool') };
      case 'sleep': return { ongoing: checked('fOngoing'), minutes: num('fMinutes'), place: val('fPlace') };
      case 'temp': return { celsius: num('fCelsius'), method: val('fMethod') };
      case 'growth': return { weight_kg: num('fWeight'), height_cm: num('fHeight') };
      case 'med': return { name: val('fMedName').trim(), dose: val('fMedDose').trim() };
      default: return {};
    }
  }

  function buildRecord() {
    const now = Math.floor(Date.now() / 1000);
    const ts = parseLocal8(qs('#fTs').value);
    if (Number.isNaN(ts)) return { error: '请选择记录时间。' };
    if (ts > now + 60) return { error: '记录时间不能晚于现在。' };
    if (ts < now - MAX_AGE_DAYS * 86400) return { error: '只能补录最近一年内的记录。' };
    const kind = S.kind;
    const data = readKindFields();
    if (kind === 'feed') {
      if (data.mode === 'breast') {
        if (!Number.isInteger(data.minutes) || data.minutes < 1 || data.minutes > 120) return { error: '亲喂分钟需为 1–120 的整数。' };
      } else if (!Number.isInteger(data.ml) || data.ml < 5 || data.ml > 400) {
        return { error: '瓶喂奶量需为 5–400 ml 的整数。' };
      }
    } else if (kind === 'sleep') {
      if (!data.ongoing && (!Number.isInteger(data.minutes) || data.minutes < 1 || data.minutes > 1440)) {
        return { error: '睡眠分钟需为 1–1440 的整数，或勾选「正在睡」。' };
      }
      if (data.ongoing) data.minutes = 0;
    } else if (kind === 'temp') {
      if (data.celsius == null || Number.isNaN(data.celsius) || data.celsius < 34 || data.celsius > 43) {
        return { error: '体温需在 34.0–43.0 ℃ 之间。' };
      }
      data.celsius = Math.round(data.celsius * 10) / 10;
    } else if (kind === 'growth') {
      if (data.weight_kg == null && data.height_cm == null) return { error: '体重和身长至少填写一项。' };
      if (data.weight_kg != null && (Number.isNaN(data.weight_kg) || data.weight_kg < 0.5 || data.weight_kg > 40)) return { error: '体重需在 0.5–40 kg 之间。' };
      if (data.height_cm != null && (Number.isNaN(data.height_cm) || data.height_cm < 20 || data.height_cm > 150)) return { error: '身长需在 20–150 cm 之间。' };
      if (data.weight_kg == null) delete data.weight_kg;
      if (data.height_cm == null) delete data.height_cm;
    } else if (kind === 'med') {
      if (!data.name) return { error: '请填写药品名称。' };
    }
    const note = qs('#fNote').value.trim();
    if (note.length > 120) return { error: '备注最多 120 字。' };
    return { record: { ts, kind, data, note } };
  }

  function syncEditingUi() {
    const title = qs('#formTitle');
    if (!title) return;
    title.textContent = S.editing ? '编辑记录' : '快速记录';
    qs('#formMode').textContent = S.editing ? '修改后同步到相机' : '';
    qs('#fSubmit').textContent = S.editing ? '保存修改' : '保存记录';
    qs('#fCancel').hidden = !S.editing;
  }

  // --- data loading & rendering ---
  function renderLoading() {
    const notice = qs('#careNotice');
    clear(notice);
    notice.append(noticeBox('正在读取记录…', '从松果 CAM 读取这一天的记录与汇总。', 'quiet'));
    notice.hidden = false;
    qs('#summaryCard').hidden = true;
    qs('#careGrid').hidden = true;
  }

  async function refreshStatus() {
    try {
      const overview = await api('/api/overview');
      if (!S.stopped) BM.updateStatus(overview);
    } catch (err) {
      if (!S.stopped) BM.updateStatus({ mode: 'device', online: false, connecting: false, error: (err && err.message) || '无法连接本机服务。' });
    }
  }

  async function load(opts) {
    opts = opts || {};
    refreshStatus();
    clearTimeout(S.timer);
    const gen = ++S.gen;
    if (!opts.soft) { S.error = null; renderLoading(); }
    try {
      const data = await api('/api/care?date=' + encodeURIComponent(S.date));
      if (S.stopped || gen !== S.gen) return;
      S.data = data;
      S.error = null;
      if (S.editing && !(data.records || []).some((r) => r.id === S.editing.id)) {
        S.editing = null; syncEditingUi(); buildTabs(); renderFields(); resetFormForDate();
      }
      renderData();
    } catch (err) {
      if (S.stopped || gen !== S.gen) return;
      S.error = { code: (err && err.code) || 'error', message: (err && err.message) || '读取记录失败，请稍后再试。' };
      renderData();
      if (['offline', 'busy', 'stale'].includes(S.error.code)) {
        S.timer = setTimeout(() => { if (!S.stopped) load({ soft: true }); }, 3000);
      }
    }
  }

  function renderData() {
    const notice = qs('#careNotice');
    const summaryCard = qs('#summaryCard');
    const grid = qs('#careGrid');
    const d = S.data;
    if (S.error || !d) {
      const err = S.error || { code: 'error', message: '暂时读不到记录。' };
      clear(notice);
      let box;
      if (err.code === 'upgrade') box = noticeBox('记录功能待相机升级', err.message || '升级到 0.3.2 后可用。');
      else if (err.code === 'offline') box = noticeBox('未连接到相机', (err.message || '请确认相机已开机并打开宝宝看护应用。') + ' 页面会自动重试。');
      else if (err.code === 'forbidden') box = noticeBox('相机拒绝了访问', err.message || '请检查配对与访问码。');
      else box = noticeBox('读取记录失败', err.message || '请稍后再试。');
      if (err.code !== 'upgrade') {
        const retry = el('button', 'btn ghost small notice-btn', '重试');
        retry.type = 'button';
        retry.addEventListener('click', () => load());
        box.querySelector('.notice-body').append(retry);
      }
      notice.append(box);
      notice.hidden = false;
      summaryCard.hidden = true;
      grid.hidden = true;
      return;
    }
    notice.hidden = true;
    clear(notice);
    summaryCard.hidden = false;
    grid.hidden = false;

    // baby profiles
    const profiles = (d.profiles && Array.isArray(d.profiles.items)) ? d.profiles.items : [];
    const activeId = d.profiles ? d.profiles.active : null;
    const sel = qs('#babySelect');
    clear(sel);
    for (const p of profiles) {
      const opt = el('option', null, p.name || '宝宝');
      opt.value = String(p.id);
      if (p.id === activeId) opt.selected = true;
      sel.append(opt);
    }

    // summary
    const summary = d.summary || {};
    const dateLabel = `${Number(d.date.slice(5, 7))}月${Number(d.date.slice(8, 10))}日 ${weekday8(d.date)}${d.date === d.today ? ' · 今天' : ''}`;
    qs('#summaryDate').textContent = dateLabel;
    const tilesBox = qs('#summaryTiles');
    clear(tilesBox);
    tilesBox.append(careTiles(summary));

    const lastFeed = qs('#lastFeed');
    const lf = d.last_feed;
    if (d.date === d.today && lf && lf.data) {
      lastFeed.textContent = `最近喂奶 · 今天 ${timeStr8(lf.ts)} · ${describeFeed(lf.data)}`;
    } else if (d.date === d.today) {
      lastFeed.textContent = '今天还没有喂奶记录。';
    } else {
      lastFeed.textContent = '';
    }

    renderTimeline(d);
  }

  function renderTimeline(d) {
    const list = qs('#recordList');
    clear(list);
    const records = (d.records || []).slice().sort((a, b) => (b.ts - a.ts) || (b.id - a.id));
    qs('#recordCount').textContent = `${records.length} 条`;
    if (!records.length) {
      const empty = el('div', 'empty-state');
      empty.innerHTML = SVG_EMPTY;
      empty.append(el('strong', null, '这一天还没有记录'), el('span', null, '从左侧选择类型，添加第一条喂奶、睡眠或换尿布记录。'));
      list.append(empty);
      return;
    }
    for (const rec of records) {
      const desc = describeRecord(rec);
      const row = el('div', 'rec k-' + rec.kind);
      const rail = el('div', 'rail');
      rail.append(el('i', 'rdot'));
      const main = el('div', 'rec-main');
      const title = el('div', 'rec-title');
      title.append(el('strong', 'rec-name', desc.name), el('span', 'rec-detail', desc.detail));
      main.append(title);
      if (rec.note) main.append(el('div', 'rec-note', rec.note));
      const actions = el('div', 'rec-actions');
      const edit = el('button', null, '编辑');
      edit.type = 'button';
      edit.addEventListener('click', () => startEdit(rec));
      const del = el('button', 'del', '删除');
      del.type = 'button';
      del.addEventListener('click', () => removeRecord(rec));
      actions.append(edit, del);
      row.append(el('time', 'rec-time', timeStr8(rec.ts)), rail, main, actions);
      list.append(row);
    }
  }

  // --- actions ---
  function startEdit(rec) {
    if (S.busy) return;
    S.editing = rec;
    S.kind = rec.kind;
    if (rec.kind === 'feed') S.feedMode = rec.data.mode === 'breast' ? 'breast' : 'bottle';
    hideFormError();
    syncEditingUi();
    buildTabs();
    renderFields(rec.data);
    qs('#fTs').value = dtLocal8(rec.ts);
    qs('#fNote').value = rec.note || '';
    qs('#formTitle').scrollIntoView({ block: 'nearest' });
    const first = qs('#kindFields input, #kindFields select');
    if (first) first.focus({ preventScroll: true });
  }

  function cancelEdit() {
    if (S.busy) return;
    S.editing = null;
    syncEditingUi();
    buildTabs();
    renderFields();
    resetFormForDate();
  }

  async function submitForm(ev) {
    ev.preventDefault();
    if (S.busy) return;
    hideFormError();
    const built = buildRecord();
    if (built.error) return showFormError(built.error);
    const editing = S.editing;
    const payload = editing
      ? { op: 'update', id: editing.id, record: built.record }
      : { op: 'add', record: built.record };
    try {
      setBusy(true);
      await api('/api/care', payload);
      S.editing = null;
      syncEditingUi();
      buildTabs();
      renderFields();
      resetFormForDate();
      await load({ soft: true });
      BM.toast(editing ? '修改已保存到相机' : '记录已保存到相机');
    } catch (err) {
      showFormError((err && err.message) || '保存失败，请稍后再试。');
    } finally {
      setBusy(false);
    }
  }

  async function removeRecord(rec) {
    if (S.busy) return;
    if (!window.confirm('删除这条记录吗？相机端的记录也会同步删除，无法撤销。')) return;
    try {
      setBusy(true);
      await api('/api/care', { op: 'delete', id: rec.id });
      if (S.editing && S.editing.id === rec.id) {
        S.editing = null;
        syncEditingUi();
        buildTabs();
        renderFields();
        resetFormForDate();
      }
      await load({ soft: true });
      BM.toast('记录已删除');
    } catch (err) {
      BM.toast((err && err.message) || '删除失败，请稍后再试。', 'err');
    } finally {
      setBusy(false);
    }
  }

  async function switchBaby(id) {
    if (!Number.isInteger(id) || S.busy) return;
    if (S.data && S.data.profiles && S.data.profiles.active === id) return;
    try {
      setBusy(true);
      await api('/api/care', { op: 'select', id });
      S.editing = null;
      syncEditingUi();
      buildTabs();
      renderFields();
      resetFormForDate();
      await load({ soft: true });
      BM.toast('已切换宝宝');
    } catch (err) {
      BM.toast((err && err.message) || '切换失败，请稍后再试。', 'err');
      load({ soft: true });
    } finally {
      setBusy(false);
    }
  }

  // --- profile dialog ---
  function openProfile() {
    if (!S.data || !S.data.profiles || S.busy) return;
    const activeId = S.data.profiles.active;
    const prof = (S.data.profiles.items || []).find((p) => p.id === activeId) || { name: '', birthday: '', sex: '' };
    S.profileId = activeId;
    qs('#profileTitle').textContent = '宝宝档案';
    qs('#pName').value = prof.name || '';
    qs('#pBirthday').value = prof.birthday || '';
    qs('#pSex').value = prof.sex || '';
    qs('#pBirthday').max = todayStr8();
    qs('#pNew').hidden = false;
    hideProfileError();
    qs('#profileDialog').showModal();
  }

  function openProfileNew() {
    S.profileId = null;
    qs('#profileTitle').textContent = '新建宝宝';
    qs('#pName').value = '';
    qs('#pBirthday').value = '';
    qs('#pSex').value = '';
    qs('#pNew').hidden = true;
    hideProfileError();
    qs('#pName').focus();
  }

  async function saveProfile() {
    if (S.busy) return;
    hideProfileError();
    const name = qs('#pName').value.trim();
    const birthday = qs('#pBirthday').value;
    const sex = qs('#pSex').value;
    if (!name) return showProfileError('请填写宝宝称呼。');
    if (name.length > 20) return showProfileError('称呼最多 20 字。');
    if (birthday && birthday > todayStr8()) return showProfileError('生日不能晚于今天。');
    const isNew = S.profileId == null;
    const profile = { name, birthday: birthday || '', sex };
    if (!isNew) profile.id = S.profileId;
    try {
      setBusy(true);
      const res = await api('/api/care', { op: 'profile', profile });
      if (isNew && res && res.profile && res.profile.id != null) {
        await api('/api/care', { op: 'select', id: res.profile.id });
      }
      qs('#profileDialog').close();
      BM.toast(isNew ? '已新建宝宝档案' : '宝宝档案已保存');
      await load({ soft: true });
    } catch (err) {
      showProfileError((err && err.message) || '保存失败，请稍后再试。');
    } finally {
      setBusy(false);
    }
  }

  // --- date navigation ---
  function updateDateControls() {
    const today = todayStr8();
    const minDate = shiftDate(today, -MAX_AGE_DAYS);
    const input = qs('#dateInput');
    input.max = today;
    input.min = minDate;
    input.value = S.date;
    qs('#dateNext').disabled = S.date >= today;
    qs('#datePrev').disabled = S.date <= minDate;
    qs('#dateToday').disabled = S.date === today;
  }

  function changeDate(next) {
    const today = todayStr8();
    const minDate = shiftDate(today, -MAX_AGE_DAYS);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(next || '')) next = today;
    if (next > today) next = today;
    if (next < minDate) next = minDate;
    S.date = next;
    try { history.replaceState(null, '', location.pathname + location.search + '#/care?date=' + encodeURIComponent(S.date)); } catch (err) { /* ignore */ }
    updateDateControls();
    if (S.editing) {
      S.editing = null;
      syncEditingUi();
      buildTabs();
      renderFields();
    }
    resetFormForDate();
    load();
  }

  function bindEvents() {
    qs('#datePrev').addEventListener('click', () => changeDate(shiftDate(S.date, -1)));
    qs('#dateNext').addEventListener('click', () => changeDate(shiftDate(S.date, 1)));
    qs('#dateToday').addEventListener('click', () => changeDate(todayStr8()));
    qs('#dateInput').addEventListener('change', (ev) => changeDate(ev.target.value));
    qs('#babySelect').addEventListener('change', (ev) => switchBaby(Number(ev.target.value)));
    qs('#profileBtn').addEventListener('click', openProfile);
    qs('#careForm').addEventListener('submit', submitForm);
    qs('#fCancel').addEventListener('click', cancelEdit);
    qs('#pCancel').addEventListener('click', () => qs('#profileDialog').close());
    qs('#pNew').addEventListener('click', openProfileNew);
    qs('#pSave').addEventListener('click', saveProfile);
  }

  function cleanup() {
    S.stopped = true;
    S.gen += 1;
    clearTimeout(S.timer);
  }

  function render(view, query) {
    S.stopped = false;
    S.gen += 1;
    S.data = null; S.error = null; S.editing = null; S.kind = 'feed'; S.feedMode = 'bottle';
    S.busy = false; S.profileId = null;
    clearTimeout(S.timer);
    view.innerHTML = SKELETON;
    const today = todayStr8();
    const minDate = shiftDate(today, -MAX_AGE_DAYS);
    let date = query ? query.get('date') : '';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date || '') || date > today || date < minDate) date = today;
    S.date = date;
    buildTabs();
    renderFields();
    syncEditingUi();
    resetFormForDate();
    updateDateControls();
    bindEvents();
    load();
    return cleanup;
  }

  BM.pages['/care'] = { render };
})();
