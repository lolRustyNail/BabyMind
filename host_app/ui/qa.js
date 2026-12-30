/* 问答：向相机端事件记录提问（只读，回答仅在本次会话显示）。 */
(function () {
  'use strict';

  const BM = window.BM;
  if (!BM) return;
  const { el, clear, api, qs, noticeBox } = BM;

  const MAX_LEN = 120;
  const SUGGESTIONS = [
    '今天动了多少次？',
    '最近一次发生了什么？',
    '今天上午活动高峰是什么时候？',
    '昨晚和今天活动对比？',
    '现在有几段录像？',
    '最近为什么提醒？',
    '宝宝睡得好吗？',
  ];

  const EMPTY_SVG = '<svg viewBox="0 0 160 120" width="150" aria-hidden="true">'
    + '<rect x="20" y="16" width="120" height="74" rx="22" fill="#fbf3e6" stroke="#ecd8bd" stroke-width="2"/>'
    + '<path d="M50 90l-6 18 26-18z" fill="#fbf3e6" stroke="#ecd8bd" stroke-width="2" stroke-linejoin="round"/>'
    + '<circle cx="54" cy="53" r="4.2" fill="#e0b98c"/><circle cx="80" cy="53" r="4.2" fill="#e0b98c"/><circle cx="106" cy="53" r="4.2" fill="#e0b98c"/>'
    + '<path d="M118 12q0 7 7 7-7 0-7 7 0-7-7-7 7 0 7-7" fill="#f4b47a"/>'
    + '</svg>';

  const SKELETON = `
  <div id="qaNotice" aria-live="polite"></div>
  <div class="qa-grid">
    <div class="qa-left">
      <article class="card qa-ask-card">
        <div class="card-head">
          <h2>问问相机记录</h2>
          <span class="spacer"></span>
          <span class="pill plain" id="qaEngine">设备端本地规则</span>
        </div>
        <p class="qa-lead">用一句话询问看护记录。回答由松果 CAM 根据事件表和仍保留的录像片段生成，只读查询，不改动相机设置。</p>
        <form id="qaForm" class="qa-form" autocomplete="off" novalidate>
          <input type="text" id="qaInput" maxlength="120" placeholder="例如：今天宝宝动了多少次？" aria-label="输入问题" enterkeyhint="send">
          <button class="btn primary" type="submit" id="qaSend">提问</button>
        </form>
        <div class="qa-meta-row">
          <span class="muted" id="qaCount">0 / 120 字</span>
          <span class="muted">问题与回答只在当前页面显示，不保存到电脑或相机</span>
        </div>
        <div class="form-error" id="qaError" role="alert" hidden></div>
        <div class="qa-chips-wrap">
          <span class="qa-chips-label">可以这样问</span>
          <div class="qa-chips" id="qaChips" role="group" aria-label="快捷问题"></div>
        </div>
      </article>
      <article class="card qa-scope-card">
        <div class="card-head"><h2>回答依据与边界</h2></div>
        <ul class="qa-scope">
          <li><b>能回答</b>：指定时段的活动次数、活动高峰、最近一条事件、录像片段数量与触发原因、昨晚与今天同期的简单对比。</li>
          <li><b>数据来源</b>：相机端事件表（板端规则记录的候选事件）与当前仍保留的录像片段。回答不分析画面，也不读取照护记录。</li>
          <li><b>不能回答</b>：健康、安全、睡眠质量、发育判断或喂奶 / 排泄等问题；这些请查看照护记录页，或直接查看宝宝。</li>
          <li><b>限制</b>：漏检、离线、跟踪中断或录像保留策略都会影响结果；不支持“明天、上周、本周”等复杂时间表达。</li>
        </ul>
      </article>
    </div>
    <article class="card qa-thread-card">
      <div class="card-head">
        <h2>本次对话</h2>
        <span class="pill plain" id="qaThreadCount">0 条</span>
        <span class="spacer"></span>
        <button class="btn ghost small" type="button" id="qaClear" disabled>清空</button>
      </div>
      <div class="qa-thread" id="qaThread" aria-live="polite"></div>
    </article>
  </div>`;

  function render(view) {
    view.innerHTML = SKELETON;
    let alive = true;
    let busy = false;
    const thread = []; // session-only: cleared on reload or 清空

    const input = qs('#qaInput');
    const send = qs('#qaSend');
    const errBox = qs('#qaError');

    function updateCount() {
      qs('#qaCount').textContent = `${Array.from(input.value).length} / ${MAX_LEN} 字`;
    }

    function showError(message) {
      errBox.textContent = message || '';
      errBox.hidden = !message;
    }

    function syncBusy() {
      send.disabled = busy;
      send.textContent = busy ? '查询中…' : '提问';
    }

    function scrollThread() {
      const box = qs('#qaThread');
      box.scrollTop = box.scrollHeight;
    }

    function renderThread() {
      const box = qs('#qaThread');
      clear(box);
      qs('#qaThreadCount').textContent = `${thread.length} 条`;
      qs('#qaClear').disabled = !thread.length || busy;
      if (!thread.length) {
        const empty = el('div', 'empty-state qa-empty');
        empty.innerHTML = EMPTY_SVG;
        empty.append(el('strong', null, '还没有提问'),
          el('span', null, '输入问题或点选左侧示例开始。回答只来自相机端记录，不会保存。'));
        box.append(empty);
        return;
      }
      for (const entry of thread) {
        const item = el('div', 'qa-item');
        const qRow = el('div', 'qa-q');
        qRow.append(el('span', 'qa-bubble-q', entry.q), el('span', 'qa-item-time', entry.timeText || ''));
        item.append(qRow);
        if (entry.pending) {
          item.append(el('div', 'qa-a pending', '正在查看相机端记录…'));
        } else if (entry.error) {
          const bad = el('div', 'qa-a error');
          bad.append(el('strong', null, '没有查到答案'), el('span', null, entry.error));
          item.append(bad);
        } else {
          const ans = el('div', 'qa-a');
          const head = el('div', 'qa-a-head');
          head.append(el('span', 'qa-engine-tag', entry.engine || '本地规则'));
          if (entry.source) head.append(el('span', 'qa-source', entry.source));
          const text = el('p', 'qa-a-text', entry.answer);
          ans.append(head, text);
          if (entry.clip) {
            const link = el('button', 'qa-clip-link', `查看相关录像片段 ${entry.clip} →`);
            link.type = 'button';
            link.addEventListener('click', () => { location.hash = '#/events?clip=' + encodeURIComponent(entry.clip); });
            ans.append(link);
          }
          item.append(ans);
        }
        box.append(item);
      }
      scrollThread();
    }

    async function ask(text) {
      const q = String(text || '').trim();
      showError('');
      if (!q) { showError('请输入想问的问题。'); input.focus(); return; }
      if (Array.from(q.replace(/\s+/g, '')).length > MAX_LEN) {
        showError('问题太长了，请控制在 120 字以内。');
        return;
      }
      if (busy) return;
      busy = true;
      syncBusy();
      const now = new Date();
      const entry = {
        q, pending: true, time: now.getTime(),
        timeText: `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`,
      };
      thread.push(entry);
      input.value = '';
      updateCount();
      renderThread();
      try {
        const res = await api('/api/ask', { q });
        if (!alive) return;
        entry.pending = false;
        entry.answer = res.answer;
        entry.source = res.source || '';
        entry.engine = res.engine || '本地规则';
        entry.clip = res.clip || null;
      } catch (err) {
        if (!alive) return;
        entry.pending = false;
        entry.error = (err && err.message) || '提问失败，请稍后再试。';
      } finally {
        busy = false;
        if (alive) { syncBusy(); renderThread(); }
      }
    }

    async function loadStatus() {
      const notice = qs('#qaNotice');
      clear(notice);
      try {
        const ov = await api('/api/overview');
        if (!alive) return;
        BM.updateStatus(ov);
        if (ov.mode === 'demo') {
          notice.append(noticeBox('演示模式',
            '当前使用合成模拟数据：问答依据的是模拟事件与模拟片段，不代表真实记录。', 'quiet'));
        } else if (!ov.online) {
          notice.append(noticeBox('未连接到松果 CAM',
            (ov.connecting ? '正在连接相机，请稍后再试。' : (ov.error || '请确认相机已开机并打开宝宝看护应用。')) + ' 离线时无法提问。'));
        } else if (!ov.version) {
          notice.append(noticeBox('正在读取相机状态', '请稍后再试。'));
        }
      } catch (err) {
        if (!alive) return;
        notice.append(noticeBox('正在读取相机状态', (err && err.message) || '稍后可再次打开本页重试。'));
      }
    }

    for (const text of SUGGESTIONS) {
      const chip = el('button', 'suggest-chip', text);
      chip.type = 'button';
      chip.addEventListener('click', () => { ask(text); });
      qs('#qaChips').append(chip);
    }

    input.addEventListener('input', () => { updateCount(); if (!errBox.hidden) showError(''); });
    qs('#qaForm').addEventListener('submit', (ev) => { ev.preventDefault(); ask(input.value); });
    qs('#qaClear').addEventListener('click', () => {
      if (busy) return;
      thread.length = 0;
      showError('');
      renderThread();
    });

    updateCount();
    syncBusy();
    renderThread();
    loadStatus();
    return function cleanup() { alive = false; };
  }

  BM.pages['/qa'] = { render };
})();
