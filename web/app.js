'use strict';
const $ = (s, r = document) => r.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const STATUS_ORDER = { update: 0, unknown: 1, unchecked: 2, ahead: 3, current: 4, skipped: 5, no_release: 6, untracked: 7, missing: 8 };
const VIEWS = ['all', 'github', 'update', 'hidden'];
const COLUMNS = [['name', 'col-name'], ['category', 'col-category'], ['version', 'col-version'], ['latest', 'col-latest'], ['status', 'col-status']];
const FALLBACK = '其他';

const SVG_ATTR = 'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"';
const NAV_SVG = {
  all: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  github: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M6 8.5v2a3 3 0 0 0 3 3h6a3 3 0 0 0 3-3v-2M12 13.5v2"/>',
  update: '<circle cx="12" cy="12" r="9"/><path d="M12 16V8"/><path d="m8.5 11.5 3.5-3.5 3.5 3.5"/>',
  hidden: '<path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-5 0-9.27-3.11-11-8a11.8 11.8 0 0 1 3.06-4.94"/><path d="M9.9 4.24A10.9 10.9 0 0 1 12 4c5 0 9.27 3.11 11 8a11.7 11.7 0 0 1-1.67 2.95"/><path d="M1 1l22 22"/>',
};
const ICON_LIB = {
  tag: '<path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V4h9l8.6 8.6a1.1 1.1 0 0 1 0 .8z"/><circle cx="7.5" cy="8.5" r="1.2" fill="currentColor"/>',
  sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>',
  briefcase: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 9h8M8 13h5M8 17h3"/>',
  book: '<path d="M2 5.5A2.5 2.5 0 0 1 4.5 3H11v17H4.5A2.5 2.5 0 0 0 2 22V5.5z"/><path d="M22 5.5A2.5 2.5 0 0 0 19.5 3H13v17h6.5a2.5 2.5 0 0 1 2.5 2V5.5z"/>',
  play: '<circle cx="12" cy="12" r="9"/><polygon points="10 8.5 16 12 10 15.5 10 8.5" fill="currentColor" stroke="none"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  sliders: '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2.2" fill="var(--surface-2)"/><circle cx="15" cy="17" r="2.2" fill="var(--surface-2)"/>',
  zap: '<polygon points="13 2 4 14 12 14 11 22 20 10 12 10 13 2"/>',
  gamepad: '<rect x="2.5" y="7" width="19" height="10" rx="4.5"/><path d="M7.5 10v4M5.5 12h4"/><circle cx="16.5" cy="10.8" r=".9" fill="currentColor"/><circle cx="18.2" cy="13" r=".9" fill="currentColor"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18h2"/>',
  code: '<polyline points="8 8 3 12 8 16"/><polyline points="16 8 21 12 16 16"/><line x1="14" y1="5" x2="10" y2="19"/>',
  chat: '<path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 8.5 8.5 0 0 1-3.8-.9L3 20.5l1.5-4.7A8.4 8.4 0 1 1 21 11.5z"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
  school: '<path d="M22 10L12 5 2 10l10 5 10-5z"/><path d="M6 12v5c0 1.7 2.7 3 6 3s6-1.3 6-3v-5"/>',
  palette: '<path d="M12 3a9 9 0 1 0 0 18h1.5a2.5 2.5 0 0 0 0-5H12a2 2 0 0 1 0-4h4.5A4.5 4.5 0 0 0 12 3z"/><circle cx="7.5" cy="10.5" r="1" fill="currentColor"/><circle cx="10.5" cy="7.5" r="1" fill="currentColor"/><circle cx="15.5" cy="8.5" r="1" fill="currentColor"/>',
  shield: '<path d="M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z"/>',
  cloud: '<path d="M17.5 19H7a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18.2 11a3.8 3.8 0 0 1-.7 8z"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z"/><circle cx="12" cy="14" r="3.2"/>',
  wrench: '<path d="M14.7 6.3a4.5 4.5 0 0 0-5.4 6.4L3 19l2 2 6.3-6.3a4.5 4.5 0 0 0 6.4-5.4l-2.6 2.6-3-3 2.6-2.6z"/>',
  star: '<polygon points="12 3 14.9 8.9 21.4 9.8 16.7 14.4 17.8 20.9 12 17.8 6.2 20.9 7.3 14.4 2.6 9.8 9.1 8.9 12 3"/>',
  rocket: '<path d="M14 4c3 0 6 1 6 6-3 3-6 5-10 6l-2-2c1-4 3-7 6-10z"/><path d="M9 15l-4 4M5 12l-2 2 4 4M12 19l-2 2-4-4"/>',
  archive: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8"/><path d="M10 13h4"/>',
};
const DEFAULT_CAT_ICON = {
  'AI 工具': 'sparkles', '效率辦公': 'briefcase', '閱讀翻譯': 'book', '影音媒體': 'play',
  '網路連線': 'globe', '系統工具': 'sliders', '遊戲輔助': 'zap', '遊戲': 'gamepad',
  '行動裝置': 'phone', '開發工具': 'code', '通訊社交': 'chat', '硬體驅動': 'cpu', '其他': 'folder',
};
const navIcon = body => `<span class="nav-ico" aria-hidden="true"><svg ${SVG_ATTR}>${body}</svg></span>`;
const catIconId = c => S.categoryIcons?.[c] || DEFAULT_CAT_ICON[c] || 'tag';
const catIconSvg = c => ICON_LIB[catIconId(c)] || ICON_LIB.tag;

const S = { items: [], categories: [], categoryIcons: {}, view: 'all', category: null, q: '', sort: { key: 'name', dir: 1 }, selected: null,
  layout: (() => { try { return localStorage.getItem('apphub-layout') === 'grid' ? 'grid' : 'table'; } catch (e) { return 'table'; } })(),
  sidebarCollapsed: (() => { try { return localStorage.getItem('apphub-sidebar') === 'collapsed'; } catch (e) { return false; } })(),
  icons: {}, requested: new Set(), scan: {}, check: {}, scannedAt: 0, checkedAt: 0, autoChecked: false, lastErrors: {},
  polling: false, settings: {}, lang: 'zh-Hant', page: 'library', version: '', dataPath: '',
  selfUpdate: null, selfChecking: false, selfError: '', dataSig: '' };
let searchTimer = null;
const QUICK_SVG = {
  update: '<path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/>',
  locate: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
  empty: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
};
let api = null;

function t(key, vars) {
  let text = I18N[S.lang]?.[key] ?? I18N.en[key] ?? key;
  for (const [k, v] of Object.entries(vars || {})) text = text.replaceAll(`{${k}}`, v);
  return text;
}
const catName = c => (I18N[S.lang]?.['cat.' + c] ?? c);
function errorText(msg) {
  const raw = String(msg || 'generic');
  const cut = raw.indexOf('|');
  const code = cut < 0 ? raw : raw.slice(0, cut);
  return I18N.en['err.' + code] ? t('err.' + code, { v: cut < 0 ? '' : raw.slice(cut + 1) || '—' }) : raw;
}
function toast(text, error = false) {
  const el = document.createElement('div');
  el.className = 'toast' + (error ? ' error' : '');
  el.innerHTML = `<span class="toast-dot" aria-hidden="true"></span><span>${esc(text)}</span>`;
  $('#toasts').append(el);
  setTimeout(() => el.remove(), error ? 6000 : 2400);
}
const report = r => { if (r && r.ok === false) toast(errorText(r.error), true); return r && r.ok !== false; };
const fmtTime = v => v ? new Date(v * 1000).toLocaleString(S.lang, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : t('sb.never');
const current = () => S.items.find(x => x.id === S.selected);
const statusLabel = s => t('st.' + s);
const sourceLabel = s => t('src.' + s);

const inScope = item => S.settings.show_non_github !== false || !!item.repo || item.source === 'custom';
function matches(item) {
  if (!inScope(item)) return false;
  if (S.view === 'hidden') { if (!item.hidden) return false; }
  else if (item.hidden) return false;
  if (S.view === 'github' && !item.repo) return false;
  if (S.view === 'update' && item.status !== 'update') return false;
  if (S.category && item.category !== S.category) return false;
  if (!S.q) return true;
  const hay = [item.name, item.path, item.repo, item.publisher, item.category, catName(item.category), item.version, item.note, item.winget_id].join(' ').toLowerCase();
  return S.q.toLowerCase().split(/\s+/).filter(Boolean).every(w => hay.includes(w));
}
function sorted(list) {
  const { key, dir } = S.sort;
  const text = (a, b) => String(a).localeCompare(String(b), S.lang, { numeric: true, sensitivity: 'base' });
  const value = x => key === 'category' ? catName(x.category) : x[key] || '';
  return [...list].sort((a, b) => {
    const c = key === 'status' ? STATUS_ORDER[a.status] - STATUS_ORDER[b.status] : text(value(a), value(b));
    return c ? c * dir : text(a.name, b.name);
  });
}

function iconHtml(item, large = false) {
  const cls = 'app-icon' + (large ? ' large' : '');
  if (S.icons[item.id]) return `<span class="${cls}"><img src="${esc(S.icons[item.id])}" alt=""></span>`;
  return `<span class="${cls}" aria-hidden="true">${esc((Array.from(item.name)[0] || '?').toUpperCase())}</span>`;
}
const pill = s => `<span class="pill ${esc(s)}" title="${esc(statusLabel(s))}">${esc(statusLabel(s))}</span>`;

function renderStatic() {
  document.documentElement.lang = S.lang;
  document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => { el.placeholder = t(el.dataset.i18nPlaceholder); });
  document.querySelectorAll('[data-i18n-aria]').forEach(el => el.setAttribute('aria-label', t(el.dataset.i18nAria)));
  document.querySelectorAll('[data-i18n-title]').forEach(el => { el.title = t(el.dataset.i18nTitle); el.setAttribute('aria-label', el.title); });
}

function renderOverview(counts) {
  const host = $('#stat-pills');
  if (host) {
    const chips = [
      ['all', counts.all],
      ...(S.settings.show_non_github !== false ? [['github', counts.github]] : []),
      ['update', counts.update],
    ];
    host.innerHTML = chips.map(([id, n]) => {
      const active = S.page === 'library' && S.view === id && !S.category;
      const cls = ['stat-chip', active ? 'active' : '', id === 'update' && n > 0 ? 'has-updates' : ''].filter(Boolean).join(' ');
      return `<button class="${cls}" data-view="${id}"><span class="stat-dot" aria-hidden="true"></span><span>${esc(t('nav.' + id))}</span><span class="stat-val">${n}</span></button>`;
    }).join('');
  }
  document.querySelectorAll('.view-btn[data-layout]').forEach(btn => {
    btn.setAttribute('aria-pressed', String(btn.dataset.layout === S.layout));
  });
}

function setSidebarCollapsed(collapsed) {
  S.sidebarCollapsed = !!collapsed;
  document.documentElement.dataset.sidebar = S.sidebarCollapsed ? 'collapsed' : '';
  const btn = $('#toggle-sidebar');
  if (btn) btn.setAttribute('aria-expanded', String(!S.sidebarCollapsed));
  try { localStorage.setItem('apphub-sidebar', S.sidebarCollapsed ? 'collapsed' : 'expanded'); } catch (e) {}
}

function renderNav() {
  const scoped = S.items.filter(inScope);
  const visible = scoped.filter(x => !x.hidden);
  const counts = { all: visible.length, github: visible.filter(x => x.repo).length, update: visible.filter(x => x.status === 'update').length, hidden: scoped.length - visible.length };
  const inLibrary = S.page === 'library';
  if (S.view === 'github' && S.settings.show_non_github === false) S.view = 'all';
  $('#views').innerHTML = VIEWS.filter(id => id !== 'github' || S.settings.show_non_github !== false).map(id => {
    const label = t('nav.' + id);
    return `<div class="nav-row"><button class="nav-item ${inLibrary && S.view === id && !S.category ? 'active' : ''}" data-view="${id}" title="${esc(label)} (${counts[id]})">
    ${navIcon(NAV_SVG[id] || NAV_SVG.all)}<span class="nav-label">${esc(label)}</span><span class="nav-count ${id === 'update' && counts[id] ? 'alert' : ''}">${counts[id]}</span></button></div>`;
  }).join('');
  renderOverview(counts);
  const base = S.view === 'hidden' ? scoped.filter(x => x.hidden) : visible;
  $('#categories').innerHTML = S.categories.map(c => {
    const n = base.filter(x => x.category === c).length;
    const label = catName(c);
    const tools = c === FALLBACK ? '' : `<span class="cat-actions"><button class="icon-btn" data-rename="${esc(c)}" title="${esc(t('m.renamecat'))}" aria-label="${esc(t('m.renamecat'))}: ${esc(label)}">✎</button><button class="icon-btn" data-remove-cat="${esc(c)}" title="${esc(t('m.delete'))}" aria-label="${esc(t('m.delete'))}: ${esc(label)}">×</button></span>`;
    return `<div class="nav-row"><button class="nav-item ${inLibrary && S.category === c ? 'active' : ''}" data-category="${esc(c)}" title="${esc(label)} (${n})">${navIcon(catIconSvg(c))}<span class="nav-label">${esc(label)}</span><span class="nav-count">${n}</span></button>${tools}</div>`;
  }).join('');
  $('#open-settings').classList.toggle('active', S.page === 'settings');
  $('#open-settings').title = t('nav.settings');
  const badge = $('#self-update-badge');
  if (badge) {
    const has = !!S.selfUpdate?.has_update;
    badge.hidden = !has;
    badge.textContent = has ? t('s.newbadge') : '';
  }
}

function quickActionsHtml(x) {
  const acts = [];
  if (x.repo && !x.missing) {
    acts.push(`<button class="row-act" data-quick="update" data-qid="${esc(x.id)}" title="${esc(t(x.status === 'update' ? 'u.update' : 'u.choose'))}" aria-label="${esc(t(x.status === 'update' ? 'u.update' : 'u.choose'))}"><svg ${SVG_ATTR}>${QUICK_SVG.update}</svg></button>`);
  }
  if (x.path) {
    acts.push(`<button class="row-act" data-quick="locate" data-qid="${esc(x.id)}" title="${esc(t('d.locate'))}" aria-label="${esc(t('d.locate'))}"><svg ${SVG_ATTR}>${QUICK_SVG.locate}</svg></button>`);
  }
  return acts.length ? `<span class="row-acts">${acts.join('')}</span>` : '';
}

function renderTable() {
  $('#thead').innerHTML = COLUMNS.map(([k, cls]) => {
    const on = S.sort.key === k;
    return `<th class="${cls} ${on ? 'sorted' : ''}" aria-sort="${on ? (S.sort.dir > 0 ? 'ascending' : 'descending') : 'none'}"><button data-sort="${k}">${esc(t('col.' + k))}${on ? (S.sort.dir > 0 ? ' ↑' : ' ↓') : ''}</button></th>`;
  }).join('');
  const list = sorted(S.items.filter(matches));
  $('#title').textContent = S.category ? catName(S.category) : t('nav.' + S.view);
  $('#count').textContent = t('count', { n: list.length });

  const isGrid = S.layout === 'grid';
  $('#app-table').hidden = isGrid || !list.length;
  $('#cards').hidden = !isGrid || !list.length;

  if (!isGrid) {
    $('#rows').innerHTML = list.map(x => `<tr data-id="${esc(x.id)}" class="${x.id === S.selected ? 'selected' : ''}" tabindex="0">
      <td><div class="app-cell">${iconHtml(x)}<div class="app-text"><div class="app-name"><span class="nav-label">${esc(x.name)}</span>${x.repo ? '<span class="gh-tag">GitHub</span>' : ''}</div>
      <div class="app-sub" title="${esc(x.path)}">${esc(x.repo || x.publisher || x.path || sourceLabel(x.source))}</div></div></div></td>
      <td title="${esc(catName(x.category))}"><span class="cat-tag"><svg ${SVG_ATTR}>${catIconSvg(x.category)}</svg><span>${esc(catName(x.category))}</span></span></td>
      <td class="mono" title="${esc(x.version)}">${x.version ? esc(x.version) : `<span class="muted">${esc(t('unknown'))}</span>`}</td>
      <td class="mono ${x.status === 'update' ? 'ver-new' : ''}" title="${esc(x.latest)}">${x.latest ? esc(x.latest) : '<span class="muted">—</span>'}</td>
      <td><div class="status-cell">${pill(x.status)}${quickActionsHtml(x)}</div></td></tr>`).join('');
    $('#cards').innerHTML = '';
  } else {
    $('#rows').innerHTML = '';
    $('#cards').innerHTML = list.map(x => `<article class="app-card ${x.id === S.selected ? 'selected' : ''}" data-id="${esc(x.id)}" tabindex="0">
      <div class="card-top">${iconHtml(x)}<div class="app-text">
        <div class="app-name"><span class="nav-label">${esc(x.name)}</span>${x.repo ? '<span class="gh-tag">GitHub</span>' : ''}</div>
        <div class="app-sub" title="${esc(x.path)}">${esc(x.repo || x.publisher || x.path || sourceLabel(x.source))}</div>
      </div></div>
      <div class="card-ver mono">
        <span title="${esc(x.version)}">${x.version ? esc(x.version) : esc(t('unknown'))}</span>
        ${x.latest ? `<span class="muted">→</span><span class="${x.status === 'update' ? 'ver-new' : ''}" title="${esc(x.latest)}">${esc(x.latest)}</span>` : ''}
      </div>
      <div class="card-foot">
        <span class="cat-tag"><svg ${SVG_ATTR}>${catIconSvg(x.category)}</svg><span>${esc(catName(x.category))}</span></span>
        <div class="card-acts">${pill(x.status)}</div>
      </div>
    </article>`).join('');
  }

  const empty = $('#empty');
  empty.hidden = list.length > 0;
  if (!list.length) {
    const msg = S.scan.running && !S.items.length ? t('e.scanning') : S.q ? t('e.nomatch') : t('e.none');
    empty.innerHTML = `<span class="empty-ico" aria-hidden="true"><svg ${SVG_ATTR}>${QUICK_SVG.empty}</svg></span><span>${esc(msg)}</span>`;
  }
  requestIcons(list);
}

let iconObserver = null;
const iconPending = new Set();
let iconFlushTimer = null;

function flushIconQueue() {
  iconFlushTimer = null;
  if (!iconPending.size || document.hidden) return;
  const ids = [...iconPending].slice(0, 24);
  ids.forEach(id => { iconPending.delete(id); S.requested.add(id); });
  api.icons(ids).then(map => {
    Object.assign(S.icons, map);
    ids.forEach(id => {
      document.querySelectorAll(`[data-id="${CSS.escape(id)}"] .app-icon`).forEach(cell => {
        if (map[id]) cell.innerHTML = `<img src="${esc(map[id])}" alt="">`;
      });
    });
    if (map[S.selected]) renderDetail(true);
    if (iconPending.size) iconFlushTimer = setTimeout(flushIconQueue, 20);
  }).catch(() => {});
}

function queueIconIds(ids) {
  let added = false;
  for (const id of ids) {
    if (!S.requested.has(id) && !S.icons[id]) { iconPending.add(id); added = true; }
  }
  if (added && !iconFlushTimer) iconFlushTimer = setTimeout(flushIconQueue, 25);
}

function requestIcons(list) {
  const need = new Set(list.filter(x => x.icon_src?.length && !S.requested.has(x.id) && !S.icons[x.id]).map(x => x.id));
  if (!need.size) return;
  if (typeof IntersectionObserver !== 'function') { queueIconIds([...need].slice(0, 30)); return; }
  if (!iconObserver) {
    iconObserver = new IntersectionObserver(entries => {
      const visibleIds = [];
      for (const entry of entries) {
        if (entry.isIntersecting) {
          const id = entry.target.dataset.id;
          iconObserver.unobserve(entry.target);
          if (id) visibleIds.push(id);
        }
      }
      if (visibleIds.length) queueIconIds(visibleIds);
    }, { root: $('.table-wrap'), rootMargin: '180px 0px' });
  } else {
    iconObserver.disconnect();
  }
  document.querySelectorAll('#rows tr[data-id], #cards .app-card[data-id]').forEach(el => {
    if (need.has(el.dataset.id)) iconObserver.observe(el);
  });
}

function renderDetail(force = false) {
  const panel = $('#detail');
  const x = current();
  if (!x) { panel.hidden = true; panel.dataset.key = ''; return; }
  const key = JSON.stringify([x, !!S.icons[x.id], S.lang, S.categories]);
  if (!force && panel.dataset.key === key) return;
  if (!force && panel.contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
  panel.dataset.key = key;
  panel.hidden = false;
  const links = [];
  if (x.homepage) links.push(`<button class="btn small" data-url="${esc(x.homepage)}">${esc(t('d.home'))}</button>`);
  if (x.repo && x.homepage !== `https://github.com/${x.repo}`) links.push(`<button class="btn small" data-url="https://github.com/${esc(x.repo)}">${esc(t('d.repo'))}</button>`);
  if (x.release_url) links.push(`<button class="btn small" data-url="${esc(x.release_url)}">${esc(t('d.releases'))}</button>`);
  if (!x.homepage && x.winget_id) links.push(`<button class="btn small" data-action="homepage">${esc(t('d.lookup'))}</button>`);
  const manual = x.version !== x.detected_version ? x.version : '';
  panel.innerHTML = `
  <div class="detail-head">${iconHtml(x, true)}<div class="app-text"><h2>${esc(x.name)}</h2><div class="app-sub">${esc(x.publisher || sourceLabel(x.source))}</div><div style="margin-top:4px">${pill(x.status)}</div></div>
    <button class="icon-btn" data-action="close" title="${esc(t('d.close'))}" aria-label="${esc(t('d.close'))}">×</button></div>
  ${x.notice ? `<div class="section"><div class="warn">${esc(I18N.en['n.' + x.notice] ? t('n.' + x.notice) : x.notice)}</div></div>` : ''}
  <div class="section"><h3>${esc(t('d.version'))}</h3>
    <div class="version-compare"><div class="version-box"><small>${esc(t('d.current'))}</small><b>${esc(x.version || t('unknown'))}</b></div><span class="ver-arrow" aria-hidden="true">→</span><div class="version-box ${x.status === 'update' ? 'highlight' : ''}"><small>${esc(t('d.latest'))}${x.published ? ' · ' + esc(x.published) : ''}</small><b>${esc(x.latest || '—')}</b></div></div>
    ${x.status === 'update' && x.source === 'steam' ? `<div class="warn">${esc(t('n.steam_update'))}</div>` : ''}
    ${x.status === 'skipped' ? `<p class="skip-note">${esc(t('d.skipped_note', { v: x.skipped_version || x.latest }))}</p>` : ''}
    ${(x.status === 'update' && x.latest) || x.status === 'skipped' || (x.repo && !x.missing) ? `<div class="btn-row">
      ${x.status === 'update' && x.release_url && x.source !== 'steam' && !x.repo ? `<button class="btn small primary" data-url="${esc(x.release_url)}">${esc(t('d.download'))}</button>` : ''}
      ${x.repo && !x.missing ? `<button class="btn small ${x.status === 'update' ? 'primary' : ''}" data-action="update">${esc(t(x.status === 'update' ? 'u.update' : 'u.choose'))}</button>` : ''}
      ${x.status === 'update' && x.latest ? `<button class="btn small" data-action="skip">${esc(t('d.skip'))}</button>` : ''}
      ${x.status === 'skipped' ? `<button class="btn small" data-action="unskip">${esc(t('d.unskip'))}</button>` : ''}
      ${x.repo && !x.missing && x.channel === 'pre' ? `<span class="pill ahead">${esc(t('u.pre'))}</span>` : ''}
    </div>` : ''}
    ${x.release_notes ? `<details style="margin-top:9px"><summary>${esc(t('d.notes'))}</summary><pre class="notes">${esc(x.release_notes)}</pre></details>` : ''}
  </div>
  <div class="section"><h3>${esc(t('d.path'))}</h3>
    ${x.path ? `<div class="path-box mono">${esc(x.path)}</div><div class="btn-row"><button class="btn small" data-action="copy">${esc(t('d.copy'))}</button><button class="btn small" data-action="locate">${esc(t('d.locate'))}</button></div>` : `<div class="muted">${esc(t('d.nopath'))}</div>`}
  </div>
  <div class="section"><h3>${esc(t('d.links'))}</h3>${links.length ? `<div class="btn-row" style="margin-top:0">${links.join('')}</div>` : `<div class="muted">${esc(t('d.nolinks'))}</div>`}</div>
  <div class="section"><h3>${esc(t('d.manage'))}</h3>
    <label class="field"><span>${esc(t('col.category'))}</span><select data-field="category">${S.categories.map(c => `<option value="${esc(c)}" ${c === x.category ? 'selected' : ''}>${esc(catName(c))}</option>`).join('')}</select></label>
    <label class="field"><span>${esc(t('d.fhome'))}</span><input data-field="homepage" value="${esc(x.homepage)}" placeholder="https://" spellcheck="false"></label>
    <label class="field"><span>${esc(t('d.fversion'))} (${esc(x.detected_version ? t('d.detected', { v: x.detected_version }) : t('d.undetected'))})</span><input data-field="version" value="${esc(manual)}" placeholder="${esc(t('d.useauto'))}" spellcheck="false"></label>
    <label class="field"><span>${esc(t('d.note'))}</span><textarea data-field="note">${esc(x.note)}</textarea></label>
    <div class="btn-row"><button class="btn small" data-action="hide">${esc(t(x.hidden ? 'd.unhide' : 'd.hide'))}</button>${x.builtin ? '' : `<button class="btn small danger" data-action="remove">${esc(t('d.remove'))}</button>`}</div>
  </div>
  <div class="section" style="border-bottom:0"><h3>${esc(t('d.info'))}</h3><dl class="kv">
    <dt>${esc(t('d.source'))}</dt><dd>${esc(sourceLabel(x.source))}</dd>
    ${x.version_source ? `<dt>${esc(t('d.versource'))}</dt><dd>${esc(t('vs.' + x.version_source))}</dd>` : ''}
    ${x.publisher ? `<dt>${esc(t('d.publisher'))}</dt><dd>${esc(x.publisher)}</dd>` : ''}${x.date ? `<dt>${esc(t('d.date'))}</dt><dd>${esc(x.date)}</dd>` : ''}
    ${x.appid ? `<dt>App ID</dt><dd class="mono">${esc(x.appid)}</dd>` : ''}${x.build ? `<dt>${esc(t('d.build'))}</dt><dd class="mono">${esc(x.build)}</dd>` : ''}
    ${x.target_build && x.target_build !== x.build ? `<dt>${esc(t('d.targetbuild'))}</dt><dd class="mono">${esc(x.target_build)}</dd>` : ''}${x.updated ? `<dt>${esc(t('d.updated'))}</dt><dd>${esc(x.updated)}</dd>` : ''}
    ${x.repo ? `<dt>${esc(t('d.repository'))}</dt><dd class="mono">${esc(x.repo)}</dd>` : ''}${x.winget_id ? `<dt>winget</dt><dd class="mono">${esc(x.winget_id)}</dd>` : ''}
  </dl></div>`;
}

function renderStatus() {
  $('#rescan').disabled = !!S.scan.running;
  ($('#rescan-label') || $('#rescan')).textContent = t(S.scan.running ? 'bar.scanning' : 'bar.rescan');
  $('#check').disabled = !!S.check.running;
  ($('#check-label') || $('#check')).textContent = S.check.running ? t('bar.checking', { d: S.check.done, t: S.check.total }) : t('bar.check');
  $('#status-left').textContent = S.scan.running ? t('sb.scanning') : S.check.running ? t('sb.checking', { d: S.check.done, t: S.check.total }) : t('sb.total', { n: S.items.length });
  $('#status-right').textContent = t('sb.last', { s: fmtTime(S.scannedAt), c: fmtTime(S.checkedAt) });
}

const segmented = (key, options) => `<div class="segmented" role="group">${options.map(([v, label]) => `<button data-set="${key}" data-value="${esc(v)}" aria-pressed="${String(S.settings[key]) === String(v)}">${esc(label)}</button>`).join('')}</div>`;
function renderSettings() {
  const c = S.settings;
  const mode = document.documentElement.dataset.mode;
  const effective = (PALETTES[c.palette] || PALETTES.paper)[mode].accent;
  $('#settings').innerHTML = `
  <div class="settings-head"><h1>${esc(t('s.title'))}</h1><button class="btn" data-close-settings>${esc(t('s.back'))}</button></div>
  <div class="settings-body">
    <div class="settings-group"><h2>${esc(t('s.general'))}</h2><div class="settings-card">
      <div class="setting"><div class="setting-text"><div class="setting-name">${esc(t('s.language'))}</div><div class="setting-desc">${esc(t('s.languagedesc'))}</div></div>
        <select id="set-language" aria-label="${esc(t('s.language'))}"><option value="system" ${c.language === 'system' ? 'selected' : ''}>${esc(t('s.system'))}</option>${LANGUAGES.map(([v, n]) => `<option value="${v}" lang="${v}" ${c.language === v ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div>
      <div class="setting"><div class="setting-text"><div class="setting-name">${esc(t('s.shownon'))}</div><div class="setting-desc">${esc(t('s.shownondesc'))}</div></div>
        <button class="switch" role="switch" aria-checked="${c.show_non_github !== false}" aria-label="${esc(t('s.shownon'))}" data-toggle="show_non_github"></button></div>
    </div></div>
    <div class="settings-group"><h2>${esc(t('s.appearance'))}</h2><div class="settings-card">
      <div class="setting"><div class="setting-name">${esc(t('s.mode'))}</div>${segmented('mode', [['system', t('s.system')], ['light', t('s.light')], ['dark', t('s.dark')]])}</div>
      <div class="setting stack"><div class="setting-name">${esc(t('s.palette'))}</div><div class="palettes">${Object.keys(PALETTES).map(p => {
        const tk = PALETTES[p][mode];
        return `<button class="palette" data-set="palette" data-value="${p}" aria-pressed="${c.palette === p}"><span class="swatch" style="background:${tk.bg}"><i style="background:${tk.accent}"></i></span><span>${esc(t('p.' + p))}</span></button>`;
      }).join('')}</div></div>
      <div class="setting"><div class="setting-text"><div class="setting-name">${esc(t('s.accent'))}</div><div class="setting-desc">${esc(t('s.accentdesc'))}</div></div>
        <div class="accent-control">${c.accent ? `<button class="btn small" data-set="accent" data-value="">${esc(t('s.accentreset'))}</button>` : ''}<input id="set-accent" type="color" value="${esc(c.accent || effective)}" aria-label="${esc(t('s.accent'))}"></div></div>
      <div class="setting"><div class="setting-name">${esc(t('s.density'))}</div>${segmented('density', [['comfortable', t('s.comfortable')], ['compact', t('s.compact')]])}</div>
      <div class="setting"><div class="setting-name">${esc(t('s.font'))}</div>${segmented('font_scale', [[90, '90%'], [100, '100%'], [110, '110%'], [120, '120%']])}</div>
    </div></div>
    <div class="settings-group"><h2>${esc(t('s.updates'))}</h2><div class="settings-card">
      <div class="setting"><div class="setting-text"><div class="setting-name">${esc(t('s.autocheck'))}</div><div class="setting-desc">${esc(t('s.autocheckdesc'))}</div></div>
        <button class="switch" role="switch" aria-checked="${!!c.auto_check}" aria-label="${esc(t('s.autocheck'))}" data-toggle="auto_check"></button></div>
      <div class="setting"><div class="setting-text"><div class="setting-name">GitHub Token</div><div class="setting-desc">${esc(t('s.tokendesc'))}</div></div>
        <div class="accent-control">${S.hasToken ? `<span class="pill current">${esc(t(S.tokenFromEnv ? 's.tokenenv' : 's.tokenset'))}</span>${S.tokenFromEnv ? '' : `<button class="btn small" data-token-clear>${esc(t('s.tokenclear'))}</button>`}`
          : `<input id="set-token" class="token-input" type="password" autocomplete="off" spellcheck="false" placeholder="ghp_…" aria-label="GitHub Token"><button class="btn small" data-token-save>${esc(t('s.tokensave'))}</button>`}</div></div>
    </div></div>
    ${networkSettingsHtml()}
    ${downloadSettingsHtml()}
    <div class="settings-group"><h2>${esc(t('s.data'))}</h2><div class="settings-card">
      <div class="setting"><div class="setting-name">${esc(t('s.datafile'))}</div><div class="data-path mono">${esc(S.dataPath)}</div></div>
      <div class="setting stack"><div class="setting-row"><div class="setting-text"><div class="setting-name">${esc(t('s.version'))}</div>
        <div class="self-ver"><span class="mono">v${esc(S.version)}</span>${(() => {
          const su = S.selfUpdate;
          if (S.selfChecking) return `<span class="muted">${esc(t('s.selfchecking'))}</span>`;
          if (su?.has_update) return `<span class="pill update">${esc(t('s.selfnew', { v: su.latest }))}</span>`;
          if (su?.checked_at) return `<span class="pill current">${esc(t('s.selfcurrent'))}</span>`;
          return '';
        })()}</div></div>
        <div class="btn-row" style="margin-top:0">${S.selfUpdate?.has_update ? `<button class="btn small primary" data-self-update="open">${esc(t('s.selfdownload'))}</button><button class="btn small" data-url="${esc(S.selfUpdate.url)}">${esc(t('d.releases'))}</button>` : ''}
          <button class="btn small" data-self-update="check" ${S.selfChecking ? 'disabled' : ''}>${esc(t(S.selfChecking ? 's.selfchecking' : 's.selfcheck'))}</button></div></div>
        ${S.selfError ? `<p class="net-result form-error">${esc(errorText(S.selfError))}</p>` : ''}
        ${S.selfUpdate?.has_update && S.selfUpdate.notes ? `<details style="margin-top:8px"><summary>${esc(t('d.notes'))}</summary><pre class="notes">${esc(S.selfUpdate.notes)}</pre></details>` : ''}
      </div>
      <div class="setting"><div class="setting-text"><div class="setting-name">${esc(t('s.reset'))}</div><div class="setting-desc">${esc(t('s.resetdesc'))}</div></div><button class="btn danger" data-reset-settings>${esc(t('s.reset'))}</button></div>
    </div></div>
  </div>`;
}
function renderPage() {
  const inSettings = S.page === 'settings';
  $('#library').hidden = inSettings;
  $('#settings').hidden = !inSettings;
  if (inSettings) renderSettings();
}
function renderAll() { renderStatic(); renderNav(); renderTable(); renderDetail(); renderStatus(); if (typeof renderQueueBar === 'function') renderQueueBar(); }

function applySettings(settings) {
  S.settings = settings;
  S.lang = resolveLanguage(settings.language);
  applyTheme(settings);
}
function snapshotSignature(snap) {
  const itemsSig = snap.items.map(x => `${x.id}|${x.version}|${x.latest}|${x.status}|${x.category}|${x.hidden ? 1 : 0}|${x.skipped_version || ''}|${x.note || ''}|${x.homepage || ''}`).join('\n');
  return JSON.stringify([snap.categories, snap.category_icons, snap.settings, snap.self_update?.latest, snap.self_update?.has_update, snap.scan.running]) + '\n' + itemsSig;
}
function apply(snap) {
  const changed = JSON.stringify(snap.settings) !== JSON.stringify(S.settings);
  if (S.scan.running && !snap.scan.running) S.requested = new Set(Object.keys(S.icons));
  S.items = snap.items; S.categories = snap.categories; S.categoryIcons = snap.category_icons || {}; S.scan = snap.scan; S.check = snap.check;
  S.scannedAt = snap.scanned_at; S.checkedAt = snap.checked_at;
  const tokenChanged = S.hasToken !== snap.has_token;
  const selfChanged = JSON.stringify(S.selfUpdate) !== JSON.stringify(snap.self_update || null);
  S.hasToken = snap.has_token; S.tokenFromEnv = snap.token_from_env; S.selfUpdate = snap.self_update || null;
  if ((tokenChanged || selfChanged) && S.page === 'settings') renderSettings();
  if (changed) applySettings(snap.settings);
  if (S.category && !S.categories.includes(S.category)) S.category = null;
  for (const [k, msg] of [['scan', snap.scan.error], ['check', snap.check.error]]) {
    if (msg && S.lastErrors[k] !== msg) toast(errorText(msg), true);
    S.lastErrors[k] = msg;
  }
  const sig = snapshotSignature(snap);
  if (sig !== S.dataSig || changed) {
    S.dataSig = sig;
    renderAll();
  } else {
    renderStatus();
    if (typeof renderQueueBar === 'function') renderQueueBar();
  }
  if (changed) renderPage();
}
async function refresh() { apply(await api.state()); }
async function poll() {
  if (S.polling) return;
  S.polling = true;
  try {
    for (;;) {
      await new Promise(r => setTimeout(r, document.hidden ? 2200 : 650));
      if (document.hidden) continue;
      await refresh();
      if (!S.scan.running && !S.autoChecked) {
        S.autoChecked = true;
        if (S.settings.auto_check) { await api.check_updates(false); await refresh(); }
      }
      if (!S.scan.running && !S.check.running) break;
    }
  } finally { S.polling = false; }
}
async function setSetting(key, value) {
  const previous = S.settings;
  applySettings({ ...S.settings, [key]: value });
  renderAll(); renderPage();
  const r = await api.update_settings({ [key]: value });
  if (!report(r)) { applySettings(previous); renderAll(); renderPage(); }
}

function modal({ title, text = '', fields = [], submit, danger = false, onSubmit }) {
  const root = $('#modal-root');
  const close = () => { root.innerHTML = ''; document.removeEventListener('keydown', onKey); };
  const onKey = e => { if (e.key === 'Escape') close(); };
  root.innerHTML = `<div class="overlay"><form class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h2>${esc(title)}</h2>${text ? `<p>${esc(text)}</p>` : ''}
    ${fields.map(f => `<div class="field"><span>${esc(f.label)}</span>${f.icons
      ? `<input type="hidden" name="${f.name}" value="${esc(f.value || 'tag')}"><div class="icon-picker" role="radiogroup" aria-label="${esc(f.label)}">${Object.entries(ICON_LIB).map(([id, svg]) =>
        `<button type="button" class="icon-opt" data-icon-field="${f.name}" data-icon-val="${id}" aria-pressed="${id === (f.value || 'tag')}" title="${id}"><svg ${SVG_ATTR}>${svg}</svg></button>`).join('')}</div>`
      : f.options
      ? `<select name="${f.name}">${f.options.map(o => `<option value="${esc(o.value)}" ${o.value === f.value ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}</select>`
      : f.pick ? `<span class="input-row"><input name="${f.name}" value="${esc(f.value || '')}" placeholder="${esc(f.placeholder || '')}" spellcheck="false"><button type="button" class="btn" data-pick="${f.name}">${esc(t('m.file'))}</button><button type="button" class="btn" data-pick-folder="${f.name}">${esc(t('m.folder'))}</button></span>`
      : `<input name="${f.name}" value="${esc(f.value || '')}" placeholder="${esc(f.placeholder || '')}" spellcheck="false">`}</div>`).join('')}
    <div class="form-error"></div><div class="modal-actions"><button type="button" class="btn" data-cancel>${esc(t('m.cancel'))}</button><button class="btn ${danger ? 'danger' : 'primary'}">${esc(submit)}</button></div></form></div>`;
  document.addEventListener('keydown', onKey);
  const form = $('form', root);
  form.addEventListener('click', async e => {
    if (e.target.closest('[data-cancel]')) close();
    const ico = e.target.closest('[data-icon-val]');
    if (ico) {
      const fn = ico.dataset.iconField, val = ico.dataset.iconVal;
      form.elements[fn].value = val;
      form.querySelectorAll(`[data-icon-field="${fn}"]`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.iconVal === val)));
      return;
    }
    const pick = e.target.dataset.pick, pickF = e.target.dataset.pickFolder;
    if (pick || pickF) { const p = await api.pick_path(!!pickF); if (p) form.elements[pick || pickF].value = p; }
  });
  $('.overlay', root).addEventListener('mousedown', e => { if (e.target.classList.contains('overlay')) close(); });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const r = await onSubmit(Object.fromEntries(new FormData(form)));
    if (r && r.ok === false) $('.form-error', form).textContent = errorText(r.error);
    else close();
  });
  (form.querySelector('input') || form.querySelector('button.primary, button.danger')).focus();
}

async function saveField(field, value) {
  const x = current();
  if (!x) return;
  if (report(await api.update_item(x.id, { [field]: value }))) { await refresh(); renderDetail(true); }
}
async function detailAction(action) {
  const x = current();
  if (action === 'close') { S.selected = null; document.querySelectorAll('#rows tr.selected, #cards .app-card.selected').forEach(r => r.classList.remove('selected')); renderDetail(); return; }
  if (!x) return;
  if (action === 'update') { openUpdater(x); return; }
  if (action === 'skip' && x.latest) { if (report(await api.update_item(x.id, { skipped_version: x.latest }))) { toast(t('t.skipped', { v: x.latest })); await refresh(); renderDetail(true); } return; }
  if (action === 'unskip') { if (report(await api.update_item(x.id, { skipped_version: '' }))) { toast(t('t.unskipped')); await refresh(); renderDetail(true); } return; }
  if (action === 'copy' && report(await api.copy_text(x.path))) toast(t('t.copied'));
  if (action === 'locate') report(await api.open_location(x.id));
  if (action === 'hide') { await api.update_item(x.id, { hidden: !x.hidden }); S.selected = null; await refresh(); }
  if (action === 'homepage') { const r = await api.fetch_homepage(x.id); if (report(r)) { toast(t('t.home')); await refresh(); renderDetail(true); } }
  if (action === 'remove') modal({ title: t('m.rmtitle', { n: x.name }), text: t('m.rmdesc'), submit: t('m.remove'), danger: true,
    onSubmit: async () => { const r = await api.remove_custom(x.id); if (r.ok) { S.selected = null; await refresh(); } return r; } });
}
function showLibrary() { if (S.page !== 'library') { S.page = 'library'; renderPage(); } }

function bindEvents() {
  document.addEventListener('click', async e => {
    const el = e.target.closest('button, tr[data-id], .app-card[data-id]');
    if (!el || el.closest('#modal-root')) return;
    const d = el.dataset;
    if (d.quick) {
      const target = S.items.find(x => x.id === d.qid);
      if (!target) return;
      if (d.quick === 'update') openUpdater(target);
      else if (d.quick === 'locate') report(await api.open_location(target.id));
      return;
    }
    if (d.layout) {
      S.layout = d.layout === 'grid' ? 'grid' : 'table';
      try { localStorage.setItem('apphub-layout', S.layout); } catch (err) {}
      renderNav(); renderTable();
      return;
    }
    if (el.id === 'toggle-sidebar') { setSidebarCollapsed(!S.sidebarCollapsed); return; }
    if (el.id === 'open-settings') { S.page = S.page === 'settings' ? 'library' : 'settings'; renderPage(); renderNav(); if (S.page === 'settings') { loadDownloadInfo(); loadNetworkInfo(); } }
    else if (el.id === 'side-tray') { await api.hide_to_tray(false); }
    else if ('closeSettings' in d) { showLibrary(); renderNav(); }
    else if (d.dl) downloadAction(d.dl);
    else if (d.net || d.netMode) networkAction(d.net, d.netMode);
    else if (d.selfUpdate === 'check') {
      S.selfChecking = true; S.selfError = ''; renderSettings();
      const r = await api.check_self_update(true);
      S.selfChecking = false;
      if (r.ok) {
        S.selfUpdate = r.info;
        toast(t(r.info.has_update ? 't.selfupdate' : 't.selfcurrent', { v: r.info.latest }));
      } else S.selfError = r.error;
      renderNav();
      if (S.page === 'settings') renderSettings();
    }
    else if (d.selfUpdate === 'open') {
      openUpdater({ id: '__apphub__', name: 'AppHub', repo: S.selfUpdate?.repo || 'platypusy/AppHub', version: S.version, channel: 'stable' });
    }
    else if ('tokenSave' in d) { const r = await api.set_github_token($('#set-token').value); if (report(r)) { toast(t('t.tokensaved')); await refresh(); renderSettings(); } }
    else if ('tokenClear' in d) { if (report(await api.clear_github_token())) { toast(t('t.tokencleared')); await refresh(); renderSettings(); } }
    else if (d.set) setSetting(d.set, d.set === 'font_scale' ? Number(d.value) : d.value);
    else if (d.toggle) setSetting(d.toggle, d.toggle === 'show_non_github' ? S.settings.show_non_github === false : !S.settings[d.toggle]);
    else if ('resetSettings' in d) modal({ title: t('s.resetconfirm'), text: t('s.resetdesc'), submit: t('s.reset'), danger: true,
      onSubmit: async () => { const r = await api.reset_settings(); if (r.ok) { applySettings(r.settings); renderAll(); renderPage(); toast(t('t.reset')); } return r; } });
    else if (d.view) { showLibrary(); S.view = d.view; S.category = null; renderAll(); }
    else if (d.category) { const same = S.page === 'library' && S.category === d.category; showLibrary(); S.category = same ? null : d.category; if (S.view === 'update') S.view = 'all'; renderAll(); }
    else if (d.sort) { S.sort = { key: d.sort, dir: S.sort.key === d.sort ? -S.sort.dir : 1 }; renderTable(); }
    else if (d.url) report(await api.open_url(d.url));
    else if (d.action) detailAction(d.action);
    else if (d.rename) modal({ title: t('m.renamecat'), fields: [
      { name: 'name', label: t('m.catname'), value: catName(d.rename) },
      { name: 'icon', label: t('m.caticon'), icons: true, value: catIconId(d.rename) },
    ], submit: t('m.save'),
      onSubmit: async f => {
        const nextName = f.name.trim() === catName(d.rename) ? d.rename : f.name.trim();
        const r = await api.rename_category(d.rename, nextName, f.icon);
        if (r.ok) { if (S.category === d.rename) S.category = nextName; await refresh(); renderDetail(true); }
        return r;
      } });
    else if (d.removeCat) modal({ title: t('m.delcat', { c: catName(d.removeCat) }), text: t('m.delcatdesc'), submit: t('m.delete'), danger: true,
      onSubmit: async () => { const r = await api.delete_category(d.removeCat); if (r.ok) { await refresh(); renderDetail(true); } return r; } });
    else if (d.id) { S.selected = S.selected === d.id ? null : d.id; document.querySelectorAll('#rows tr, #cards .app-card').forEach(r => r.classList.toggle('selected', r.dataset.id === S.selected)); if (S.selected) queueIconIds([S.selected]); renderDetail(true); }
  });
  $('#rows').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.dataset.id) e.target.click(); });
  $('#cards').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.dataset.id) e.target.click(); });
  $('#detail').addEventListener('change', e => { const f = e.target.dataset.field; if (f) saveField(f, e.target.value); });
  $('#settings').addEventListener('change', e => {
    if (e.target.id === 'set-language') setSetting('language', e.target.value);
    if (e.target.id === 'set-accent') setSetting('accent', e.target.value);
  });
  $('#settings').addEventListener('input', e => { if (e.target.id === 'set-accent') applyTheme({ ...S.settings, accent: e.target.value }); });
  $('#search').addEventListener('input', e => {
    const val = e.target.value.trim();
    clearTimeout(searchTimer);
    if (!val) { S.q = ''; renderTable(); return; }
    searchTimer = setTimeout(() => { S.q = val; renderTable(); }, 110);
  });
  $('#rescan').addEventListener('click', async () => { await api.rescan(); await refresh(); poll(); });
  $('#bg-update').addEventListener('click', () => { if (Q.state.running || Q.state.counts?.ready) openQueueModal(); else openBatchUpdateModal(); });
  $('#check').addEventListener('click', async () => {
    S.autoChecked = true;
    await api.check_updates(true); await refresh();
    if (S.check.running) poll(); else toast(t('t.nocheck'));
  });
  $('#add-category').addEventListener('click', () => modal({ title: t('m.addcat'), fields: [
    { name: 'name', label: t('m.catname'), placeholder: t('m.catph') },
    { name: 'icon', label: t('m.caticon'), icons: true, value: 'tag' },
  ], submit: t('m.add'),
    onSubmit: async f => { const r = await api.add_category(f.name, f.icon); if (r.ok) await refresh(); return r; } }));
  $('#add-app').addEventListener('click', () => modal({ title: t('m.addapp'), fields: [
    { name: 'name', label: t('m.name'), placeholder: t('m.required') },
    { name: 'path', label: t('m.path'), pick: true, placeholder: t('m.pathph') },
    { name: 'repo', label: t('m.repo'), placeholder: t('m.repoph') },
    { name: 'homepage', label: t('d.fhome'), placeholder: 'https://' },
    { name: 'version', label: t('m.version'), placeholder: t('m.versionph') },
    { name: 'category', label: t('col.category'), options: S.categories.map(c => ({ value: c, label: catName(c) })), value: S.category || FALLBACK },
  ], submit: t('m.add'), onSubmit: async f => {
    const r = await api.add_custom(f);
    if (r.ok) { S.selected = r.id; await refresh(); if (f.repo.trim()) { await api.check_updates(false); await refresh(); poll(); } toast(t('t.added')); }
    return r;
  } }));
  document.addEventListener('keydown', e => {
    if (e.ctrlKey && e.key.toLowerCase() === 'f') { e.preventDefault(); showLibrary(); renderNav(); $('#search').focus(); $('#search').select(); }
    if (e.ctrlKey && e.key.toLowerCase() === 'b') { e.preventDefault(); setSidebarCollapsed(!S.sidebarCollapsed); }
    if (e.key === 'Escape' && !$('#modal-root').children.length) {
      if (S.page === 'settings') { showLibrary(); renderNav(); }
      else if (S.selected) detailAction('close');
    }
  });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    if (S.settings.mode === 'system') { applyTheme(S.settings); renderPage(); }
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && api) {
      refresh();
      if (typeof syncQueueState === 'function') syncQueueState();
      if (iconPending.size && !iconFlushTimer) iconFlushTimer = setTimeout(flushIconQueue, 30);
    }
  });
}

let booted = false;
async function boot() {
  if (booted || !window.pywebview?.api) return;
  booted = true;
  api = window.pywebview.api;
  setSidebarCollapsed(S.sidebarCollapsed);
  bindEvents();
  const first = await api.bootstrap();
  S.version = first.version; S.dataPath = first.data_path;
  const bv = $('#brand-ver'); if (bv) bv.textContent = 'v' + S.version;
  apply(first);
  if (typeof syncQueueState === 'function') syncQueueState();
  poll();
}
window.addEventListener('pywebviewready', boot);
boot();
