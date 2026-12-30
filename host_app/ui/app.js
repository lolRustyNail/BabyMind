/* BabyMind PC companion — shell, shared helpers and the local device API client. */
(function () {
  'use strict';

  const TZ8 = 8 * 3600 * 1000;
  const TOKEN_KEY = 'bm_host_token';

  function qs(sel, root) { return (root || document).querySelector(sel); }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  }

  // --- theme: follow system / day / night view (夜览). Only a UI preference, kept in localStorage. ---
  const THEME_KEY = 'bm_host_theme';
  const THEME_CHOICES = ['auto', 'day', 'night'];
  const darkQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  const THEME_NAMES = { auto: '跟随系统', day: '日间', night: '夜览' };
  let themeChoice = 'auto';
  try {
    const savedTheme = localStorage.getItem(THEME_KEY);
    if (THEME_CHOICES.indexOf(savedTheme) >= 0) themeChoice = savedTheme;
  } catch (err) { themeChoice = 'auto'; }

  function resolveTheme(choice) {
    if (choice === 'night') return 'night';
    if (choice === 'day') return 'day';
    return darkQuery && darkQuery.matches ? 'night' : 'day';
  }

  function applyTheme(choice, persist) {
    if (THEME_CHOICES.indexOf(choice) < 0) choice = 'auto';
    themeChoice = choice;
    const resolved = resolveTheme(choice);
    const root = document.documentElement;
    root.setAttribute('data-theme', resolved);
    root.setAttribute('data-theme-choice', choice);
    const sel = qs('#themeSel');
    if (sel && sel.value !== choice) sel.value = choice;
    if (persist) {
      try { localStorage.setItem(THEME_KEY, choice); } catch (err) { /* private mode */ }
    }
    return resolved;
  }

  applyTheme(themeChoice, false);

  // --- time helpers (all displayed in UTC+8, matching the camera's day boundaries) ---
  function dayStr8(ts) { return new Date(ts * 1000 + TZ8).toISOString().slice(0, 10); }
  function todayStr8() { return dayStr8(Date.now() / 1000); }
  function timeStr8(ts) { return new Date(ts * 1000 + TZ8).toISOString().slice(11, 16); }
  function dtLocal8(ts) { return new Date(ts * 1000 + TZ8).toISOString().slice(0, 16); }
  function stamp8(ts) { return new Date(ts * 1000 + TZ8).toISOString().slice(5, 19).replace('T', ' '); }
  function fullTime8(ts) { return new Date(ts * 1000 + TZ8).toISOString().slice(0, 19).replace('T', ' '); }

  function parseLocal8(str) {
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(str || '')) return NaN;
    const ms = Date.parse(str + ':00+08:00');
    return Number.isNaN(ms) ? NaN : Math.floor(ms / 1000);
  }

  function weekday8(dateStr) {
    const parts = String(dateStr || '').split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return '';
    const names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
    return names[new Date(Date.UTC(parts[0], parts[1] - 1, parts[2])).getUTCDay()] || '';
  }

  function shiftDate(dateStr, delta) {
    const parts = String(dateStr).split('-').map(Number);
    const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + delta));
    return dt.toISOString().slice(0, 10);
  }

  function fmtClock8(date) {
    const t = new Date(date.getTime() + TZ8);
    const hour = String(t.getUTCHours()).padStart(2, '0');
    const min = String(t.getUTCMinutes()).padStart(2, '0');
    return `${t.getUTCMonth() + 1}月${t.getUTCDate()}日 ${weekday8(t.toISOString().slice(0, 10))} ${hour}:${min}`;
  }

  function fmtDuration(min) {
    min = Math.max(0, Math.round(Number(min) || 0));
    if (!min) return '0 分';
    const h = Math.floor(min / 60), m = min % 60;
    if (!h) return `${m} 分`;
    return m ? `${h} 小时 ${m} 分` : `${h} 小时`;
  }

  function fmtSeconds(sec) {
    sec = Math.max(0, Math.round(Number(sec) || 0));
    if (!sec) return '未记录';
    if (sec < 60) return '不足 1 分';
    return fmtDuration(sec / 60);
  }

  // --- enum labels (same values as the camera's carelog) ---
  const SIDE = { left: '左侧', right: '右侧', both: '双侧' };
  const BOTTLE = { breast: '母乳', formula: '配方奶', mixed: '混合' };
  const LEVEL = { low: '量少', mid: '中量', high: '量大' };
  const POOP_COLOR = { yellow: '黄色', yellowgreen: '黄绿色', green: '绿色', brown: '棕色', black: '黑色', red: '红色', white: '白色' };
  const STOOL = { watery: '水样', paste: '糊状', formed: '成形', hard: '干硬', loose: '稀便' };
  const PLACE = { crib: '婴儿床', bed: '大床', stroller: '推车', held: '抱着' };
  const METHOD = { axillary: '腋温', ear: '耳温', forehead: '额温', rectal: '肛温' };
  const KIND = { feed: { name: '喂奶' }, pee: { name: '小便' }, poop: { name: '大便' }, sleep: { name: '睡眠' }, temp: { name: '体温' }, growth: { name: '生长' }, med: { name: '用药' } };

  function describeFeed(d) {
    if (!d) return '';
    const spit = d.spit ? ' · 吐奶' : '';
    if (d.mode === 'breast') return `亲喂 · ${SIDE[d.side] || ''} ${d.minutes} 分钟${spit}`;
    return `瓶喂 · ${BOTTLE[d.type] || ''} ${d.ml} ml${spit}`;
  }

  function describeRecord(rec) {
    const d = (rec && rec.data) || {};
    switch (rec && rec.kind) {
      case 'feed': return { name: '喂奶', detail: describeFeed(d) };
      case 'pee': return { name: '小便', detail: `${LEVEL[d.amt] || ''}${d.leak ? ' · 侧漏' : ''}` };
      case 'poop': return { name: '大便', detail: [LEVEL[d.amt], POOP_COLOR[d.color], STOOL[d.stool]].filter(Boolean).join(' · ') };
      case 'sleep': return { name: '睡眠', detail: d.ongoing ? `正在睡 · ${PLACE[d.place] || ''}` : `${fmtDuration(d.minutes)} · ${PLACE[d.place] || ''}` };
      case 'temp': return { name: '体温', detail: `${Number(d.celsius).toFixed(1)} ℃ · ${METHOD[d.method] || ''}` };
      case 'growth': return { name: '生长', detail: [d.weight_kg != null ? `体重 ${d.weight_kg} kg` : null, d.height_cm != null ? `身长 ${d.height_cm} cm` : null].filter(Boolean).join(' · ') };
      case 'med': return { name: '用药', detail: [d.name, d.dose].filter(Boolean).join(' · ') };
      default: return { name: (rec && rec.kind) || '', detail: '' };
    }
  }

  // --- token & local API ---
  let memoToken = '';
  try { memoToken = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (err) { memoToken = ''; }
  (function adoptToken() {
    const params = new URLSearchParams(location.search);
    const fromUrl = params.get('t');
    if (fromUrl && /^[0-9a-f]{48}$/.test(fromUrl)) {
      memoToken = fromUrl;
      try { sessionStorage.setItem(TOKEN_KEY, fromUrl); } catch (err) { /* private mode */ }
      params.delete('t');
      const rest = params.toString();
      history.replaceState(null, '', location.pathname + (rest ? '?' + rest : '') + location.hash);
    }
  })();

  class ApiError extends Error {
    constructor(status, code, message) {
      super(message);
      this.status = status;
      this.code = code;
    }
  }

  const HTTP_FALLBACK = {
    400: '请求内容不符合要求。', 403: '访问凭据无效，请从启动窗口重新打开页面。',
    404: '没有找到对应内容。', 409: '相机暂不支持这项功能。', 503: '未连接到松果 CAM。',
  };

  async function api(path, body, options = {}) {
    let res;
    try {
      res = await fetch(path, {
        method: options.method || (body === undefined ? 'GET' : 'POST'),
        headers: Object.assign({ Authorization: 'Bearer ' + memoToken },
          body === undefined ? {} : { 'Content-Type': 'application/json' }),
        body: body === undefined ? undefined : JSON.stringify(body),
        cache: 'no-store',
        redirect: 'error',
        signal: options.signal || AbortSignal.timeout(options.timeout || (body === undefined ? 12000 : 9000)),
      });
    } catch (err) {
      throw new ApiError(0, 'network', '无法连接本机服务，请确认电脑端程序仍在运行。');
    }
    if (options.stream && res.ok) return res.body;
    let data = null;
    try { data = await res.json(); } catch (err) { data = null; }
    if (!res.ok) {
      throw new ApiError(res.status, (data && data.error) || 'error',
        (data && data.message) || HTTP_FALLBACK[res.status] || '请求失败，请稍后再试。');
    }
    return data;
  }

  async function download(path, timeoutMs) {
    let res;
    try {
      res = await fetch(path, {
        headers: { Authorization: 'Bearer ' + memoToken },
        cache: 'no-store',
        signal: AbortSignal.timeout(timeoutMs || 45000),
      });
    } catch (err) {
      throw new ApiError(0, 'network', '无法连接本机服务，请确认电脑端程序仍在运行。');
    }
    if (!res.ok) {
      let data = null;
      try { data = await res.json(); } catch (err) { data = null; }
      throw new ApiError(res.status, (data && data.error) || 'error',
        (data && data.message) || HTTP_FALLBACK[res.status] || '导出失败，请稍后再试。');
    }
    const disposition = res.headers.get('Content-Disposition') || '';
    const match = /filename="([^"]+)"/.exec(disposition);
    return { blob: await res.blob(), filename: match ? match[1] : 'babymind-download' };
  }

  function saveBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => { try { URL.revokeObjectURL(url); } catch (err) { /* ignore */ } }, 30000);
  }

  let toastTimer = 0;
  function toast(message, kind) {
    const node = qs('#toast');
    if (!node) return;
    node.textContent = message;
    node.className = 'toast' + (kind === 'err' ? ' err' : '');
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 2600);
  }

  function noticeBox(title, text, kind) {
    const box = el('div', 'notice' + (kind ? ' ' + kind : ''));
    const icon = el('span', 'notice-icon');
    icon.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5"/><circle cx="12" cy="16.4" r=".9" fill="currentColor"/></svg>';
    const body = el('div', 'notice-body');
    body.append(el('strong', null, title), el('span', null, text));
    box.append(icon, body);
    return box;
  }

  // --- sidebar / top bar status ---
  function updateStatus(data) {
    const dot = qs('#sideDot'), name = qs('#sideDevice'), meta = qs('#sideMeta'), pill = qs('#connPill');
    if (!dot) return;
    dot.className = 'dot';
    pill.className = 'pill plain';
    if (!data) {
      name.textContent = '松果 CAM';
      meta.textContent = '正在读取连接状态…';
      pill.textContent = '连接中…';
      return;
    }
    if (data.mode === 'demo') {
      dot.classList.add('demo');
      name.textContent = '演示模式';
      meta.textContent = '模拟数据 · 不连接相机';
      pill.className = 'pill warn';
      pill.textContent = '演示模式 · 模拟数据';
      return;
    }
    if (data.online) {
      dot.classList.add('online');
      name.textContent = '松果 CAM';
      const extra = data.care_supported ? '支持记录' : '记录需升级 0.3.2';
      meta.textContent = `固件 ${data.version || '未知'}${data.host ? ' · ' + data.host : ''} · ${extra}`;
      pill.className = 'pill good';
      pill.textContent = `相机在线 · ${data.version || '已连接'}`;
      return;
    }
    dot.classList.add('offline');
    name.textContent = '松果 CAM 未连接';
    meta.textContent = data.error || (data.connecting ? '正在连接相机…' : '请确认相机已开机并打开宝宝看护');
    if (data.connecting) {
      pill.className = 'pill plain';
      pill.textContent = '正在连接相机…';
    } else {
      pill.className = 'pill warn';
      pill.textContent = '相机离线';
    }
  }

  // --- shared care tiles (also used by the records page) ---
  function tile(kind, label, value, sub, textValue) {
    const box = el('div', 'tile k-' + kind);
    const lab = el('span', 't-label');
    lab.append(el('i', 'kdot'), el('span', null, label));
    const val = el('div', 't-value' + (textValue ? ' text' : ''));
    if (Array.isArray(value)) {
      val.append(document.createTextNode(String(value[0])));
      if (value.length > 1) val.append(el('small', null, String(value[1])));
    } else {
      val.textContent = String(value);
    }
    box.append(lab, val);
    if (sub) box.append(el('div', 't-sub', sub));
    return box;
  }

  function careTiles(s) {
    s = s || {};
    const wrap = el('div', 'tiles');
    wrap.append(tile('feed', '喂奶', [s.feed_cnt || 0, '次'], `亲喂 ${s.breast_min || 0} 分 · 瓶喂 ${s.bottle_ml || 0} ml`));
    wrap.append(tile('pee', '小便', [s.pee || 0, '次']));
    wrap.append(tile('poop', '大便', [s.poop || 0, '次']));
    wrap.append(tile('sleep', '睡眠', s.sleep_min ? fmtDuration(s.sleep_min) : '0 分', '', true));
    const temp = s.temp && s.temp.celsius != null ? s.temp : null;
    wrap.append(temp
      ? tile('temp', '体温', [Number(temp.celsius).toFixed(1), '℃'], `最近 ${timeStr8(temp.ts)}`)
      : tile('temp', '体温', '—', '这一天未测'));
    const growth = s.growth || {};
    let growthValue = '—';
    let growthSub = '';
    if (growth.weight_kg != null) {
      growthValue = [growth.weight_kg, 'kg'];
      if (growth.height_cm != null) growthSub = `身长 ${growth.height_cm} cm`;
    } else if (growth.height_cm != null) {
      growthValue = [growth.height_cm, 'cm'];
    }
    wrap.append(tile('growth', '生长', growthValue, growthSub));
    wrap.append(tile('med', '用药', [s.med || 0, '次']));
    return wrap;
  }

  // --- router ---
  const pages = {};
  const ROUTES = {
    '/nursery': { title: '看护台', sub: '松果 CAM 实时看护' },
    '/alerts': { title: '提醒中心', sub: '管理电脑端提醒，查看本次运行期间的变化' },
    '/device': { title: '设备管理', sub: '连接状态、看护范围与相机设置' },
    '/system': { title: '系统设置', sub: '相机连接、功能检查与本机缓存' },
    '/setup': { title: '连接引导', sub: '让这台电脑连接松果 CAM' },
    '/report': { title: '看护日报', sub: '按北京时间汇总活动、照护、提醒与录像' },
    '/trends': { title: '照护趋势', sub: '按天对照喂养、睡眠、排便与生长记录' },
    '/audio': { title: '听音与对讲', sub: '在局域网内听听宝宝，按住说话或播放安抚声' },
    '/care': { title: '记录', sub: '喂奶 · 大小便 · 睡眠 · 体温 · 生长 · 用药（保存在相机端）' },
    '/events': { title: '事件中心', sub: '录像片段 · 点位提醒 · 抽帧回放（来自相机端）' },
    '/diary': { title: '成长日记', sub: '按天汇总照护记录、看护活动与录像片段（只读 · 数据来自相机）' },
    '/qa': { title: '问答', sub: '向相机端事件记录提问 · 回答只读、仅本次会话显示' },
    '/ai': { title: 'AI 与隐私', sub: '选择片段解读方式，管理画面和提示词的使用权限' },
    '/story': { title: '睡前故事', sub: '本机 VoxCPM2 声音克隆与设计，安全推送至松果 CAM 播放' },
    '/export': { title: '导出', sub: '照护记录 · 事件清单 · 录像抽帧 · 摘要（文件下载到电脑，数据源在相机）' },
  };

  function parseHash() {
    const raw = location.hash.replace(/^#/, '') || '/nursery';
    const idx = raw.indexOf('?');
    const path = (idx < 0 ? raw : raw.slice(0, idx)) || '/nursery';
    const query = new URLSearchParams(idx < 0 ? '' : raw.slice(idx + 1));
    return { path, query };
  }

  let leaveFn = null;
  function route() {
    const { path, query } = parseHash();
    const key = ROUTES[path] ? path : '/nursery';
    if (leaveFn) { try { leaveFn(); } catch (err) { /* page already gone */ } leaveFn = null; }
    document.querySelectorAll('.nav-btn').forEach((btn) => {
      const on = btn.getAttribute('data-route') === key;
      btn.classList.toggle('active', on);
      if (on) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
    });
    qs('#pageTitle').textContent = ROUTES[key].title;
    qs('#pageSub').textContent = ROUTES[key].sub;
    document.title = `${ROUTES[key].title} · BabyMind 松果看护`;
    const view = qs('#view');
    clear(view);
    window.scrollTo(0, 0);
    if (document.documentElement.classList.contains('bm-native-window')) view.scrollTop=0;
    const page = pages[key];
    if (page) leaveFn = page.render(view, query) || null;
  }

  window.addEventListener('hashchange', route);
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.nav-btn').forEach((btn) => {
      btn.addEventListener('click', () => { location.hash = '#' + btn.getAttribute('data-route'); });
    });
    const clock = qs('#clock');
    const tickClock = () => { clock.textContent = fmtClock8(new Date()); };
    tickClock();
    setInterval(tickClock, 1000);
    const themeSel = qs('#themeSel');
    if (themeSel) {
      themeSel.value = themeChoice;
      themeSel.addEventListener('change', () => {
        const resolved = applyTheme(themeSel.value, true);
        toast(resolved === 'night' ? '已开启夜览（界面与画面柔光）' : '已切换到日间');
      });
    }
    if (darkQuery) {
      const onScheme = () => {
        if (themeChoice !== 'auto') return;
        const resolved = applyTheme('auto', false);
        if (resolved === 'night') toast('系统已切换到深色，界面进入夜览');
      };
      if (darkQuery.addEventListener) darkQuery.addEventListener('change', onScheme);
      else if (darkQuery.addListener) darkQuery.addListener(onScheme);
    }
    route();
    if (!location.hash) {
      api('/api/system').then(data => {
        if (!location.hash && !data.demo && !data.online && data.address.first)
          location.replace('#/setup');
      }).catch(() => {});
    }
  });

  window.BM = {
    pages, qs, el, clear, api, ApiError, toast, updateStatus, noticeBox, tile, careTiles, download, saveBlob,
    applyTheme, setTheme: (choice) => applyTheme(choice, true),
    themeChoice: () => themeChoice, resolvedTheme: () => document.documentElement.getAttribute('data-theme'),
    THEME_NAMES,
    dayStr8, todayStr8, timeStr8, dtLocal8, parseLocal8, weekday8, shiftDate, stamp8, fullTime8,
    fmtDuration, fmtSeconds, describeFeed, describeRecord,
    KIND, SIDE, BOTTLE, LEVEL, POOP_COLOR, STOOL, PLACE, METHOD,
  };
})();
