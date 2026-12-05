'use strict';
/* GitHub 更新視窗：選擇正式版或測試版、挑選檔案、下載驗證後由使用者確認安裝。 */
const UP = { item: null, releases: [], source: '', mode: '', channel: 'stable', bestStable: '', bestPre: '', tag: null, asset: null, showAll: false,
  loading: false, error: '', task: null, timer: null };
const UP_BUSY = ['downloading', 'installing', 'extracting'];

function upParse(v) {
  const s = String(v || '').split('+')[0];
  const m = s.match(/\d+(?:\.\d+)*/);
  if (!m) return null;
  const nums = m[0].split('.').map(Number);
  while (nums.length > 1 && nums[nums.length - 1] === 0) nums.pop();
  const pre = /(alpha|beta|rc|dev|pre|nightly)/i.test(s.slice(m.index + m[0].length));
  return { nums, pre };
}
function upCompare(a, b) {
  const pa = upParse(a), pb = upParse(b);
  if (!pa || !pb) return null;
  for (let i = 0; i < Math.max(pa.nums.length, pb.nums.length); i++) {
    const d = (pa.nums[i] || 0) - (pb.nums[i] || 0);
    if (d) return Math.sign(d);
  }
  return pa.pre === pb.pre ? 0 : pa.pre ? -1 : 1;
}
const upSize = n => !n ? t('u.size_unknown') : n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
const upVisible = () => UP.releases.filter(r => UP.channel === 'pre' || !r.prerelease);
const upRelease = () => UP.releases.find(r => r.tag === UP.tag);
const upBest = () => (UP.channel === 'pre' ? UP.bestPre : UP.bestStable) || '';
const upActionLabel = a => t({ install: 'u.act_install', extract: 'u.act_extract', place: 'u.act_place' }[a] || 'u.act_reveal');

function openUpdater(item) {
  Object.assign(UP, { item, releases: [], source: '', tag: null, asset: null, showAll: false, loading: true, error: '', task: null });
  UP.channel = item.channel === 'pre' ? 'pre' : 'stable';
  upRender();
  api.update_task().then(task => { if (task.item_id === item.id && task.stage !== 'idle') { UP.task = task; upRender(); upWatch(); } });
  api.list_releases(item.id).then(r => {
    UP.loading = false;
    if (!r.ok) { UP.error = errorText(r.error); upRender(); return; }
    UP.releases = r.releases; UP.source = r.source; UP.mode = r.mode; UP.bestStable = r.best_stable; UP.bestPre = r.best_pre;
    upSelect(upBest() || upVisible()[0]?.tag || null);
  });
}
function upSelect(tag) {
  UP.tag = tag; UP.asset = null; UP.showAll = false;
  const rel = upRelease();
  if (rel && rel.assets === null) {
    upRender();
    api.release_assets(UP.item.id, tag).then(r => {
      if (r.ok) rel.assets = r.assets; else UP.error = errorText(r.error);
      upPickAsset(); upRender();
    });
    return;
  }
  upPickAsset(); upRender();
}
function upPickAsset() {
  const rel = upRelease();
  UP.asset = rel?.assets?.find(a => a.recommended)?.name || rel?.assets?.find(a => !a.hidden)?.name || null;
}
function upClose() {
  clearInterval(UP.timer); UP.timer = null;
  $('#modal-root').innerHTML = '';
  document.removeEventListener('keydown', upKey);
}
function upKey(e) { if (e.key === 'Escape') upClose(); }

function upReleaseRows() {
  const list = upVisible();
  if (!list.length) return `<div class="empty small-empty">${esc(t('u.norelease'))}</div>`;
  const best = UP.releases.find(r => r.tag === upBest());
  const note = best && ['same', 'older'].includes(best.relation) ? `<p class="muted up-note">${esc(t('u.uptodate'))}</p>` : '';
  return `${note}<div class="rel-list" role="radiogroup" aria-label="${esc(t('u.versions'))}">${list.map(r => {
    const skipped = UP.item.skipped_version && (r.tag === UP.item.skipped_version || (r.version && upCompare(r.version, UP.item.skipped_version) === 0));
    const badges = [r.tag === upBest() ? `<span class="pill current">${esc(t('u.badge_latest'))}</span>` : '',
      r.prerelease ? `<span class="pill ahead">${esc(t('u.pre'))}</span>` : '',
      skipped ? `<span class="pill skipped">${esc(t('u.badge_skipped'))}</span>` : '',
      r.relation === 'same' ? `<span class="pill">${esc(t('u.badge_installed'))}</span>` : '',
      r.relation === 'older' ? `<span class="pill older">${esc(t('u.badge_older'))}</span>` : ''].join('');
    return `<label class="rel-row ${r.tag === UP.tag ? 'on' : ''}"><input type="radio" name="up-rel" value="${esc(r.tag)}" ${r.tag === UP.tag ? 'checked' : ''}>
      <span class="rel-main"><b class="mono">${esc(r.tag)}</b>${r.name && r.name !== r.tag ? `<span class="muted"> · ${esc(r.name)}</span>` : ''}</span>
      <span class="rel-badges">${badges}</span><span class="muted rel-date">${esc(r.published)}</span></label>`;
  }).join('')}</div>`;
}
function upAssetRows() {
  const rel = upRelease();
  if (!rel) return '';
  if (rel.assets === null) return `<div class="muted">${esc(t('u.loading'))}</div>`;
  const hiddenCount = rel.assets.filter(a => a.hidden).length;
  const shown = rel.assets.filter(a => UP.showAll || !a.hidden);
  if (!shown.length) return `<div class="muted">${esc(t('u.noassets'))}</div>${hiddenCount ? `<button class="btn small" data-up="showall">${esc(t('u.showall', { n: hiddenCount }))}</button>` : ''}`;
  return `<div class="rel-list" role="radiogroup" aria-label="${esc(t('u.files'))}">${shown.map(a => `<label class="rel-row ${a.name === UP.asset ? 'on' : ''}">
      <input type="radio" name="up-asset" value="${esc(a.name)}" ${a.name === UP.asset ? 'checked' : ''}>
      <span class="rel-main mono">${esc(a.name)}</span><span class="rel-badges">${a.recommended ? `<span class="pill current">${esc(t('u.badge_rec'))}</span>` : ''}</span>
      <span class="muted rel-date">${esc(upSize(a.size))}</span></label>`).join('')}</div>
    ${hiddenCount && !UP.showAll ? `<button class="btn small" data-up="showall" style="margin-top:6px">${esc(t('u.showall', { n: hiddenCount }))}</button>` : ''}`;
}
function upTaskView() {
  const k = UP.task;
  const name = esc(UP.item.name);
  if (k.stage === 'downloading') {
    const pct = k.total ? Math.min(100, Math.round(k.received / k.total * 100)) : 0;
    return `<p class="mono">${esc(k.asset)}</p><div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${k.total ? pct : 30}%"></i></div>
      <p class="muted">${esc(t('u.downloading', { d: upSize(k.received), t: k.total ? upSize(k.total) : '?' }))}</p>
      <div class="modal-actions"><button class="btn" data-up="cancel">${esc(t('u.cancel'))}</button></div>`;
  }
  if (k.stage === 'ready') {
    const sig = k.signature;
    const sigLine = !sig ? '' : sig.status === 'valid' ? `<li class="ok">${esc(t('u.sig_ok', { s: sig.signer || '—' }))}</li>`
      : sig.status === 'unsigned' ? `<li class="warnline">${esc(t('u.sig_none'))}</li>` : `<li class="bad">${esc(t('u.sig_bad'))}</li>`;
    return `<p class="mono">${esc(k.asset)}</p><ul class="checks">
      <li class="${k.hash === 'verified' ? 'ok' : 'warnline'}">${esc(t(k.hash === 'verified' ? 'u.hash_ok' : 'u.hash_none'))}</li>${sigLine}</ul>
      ${k.action === 'install' ? `<p class="muted">${esc(t('u.install_hint', { n: UP.item.name }))}</p>` : ''}
      ${k.action === 'extract' ? `<p class="muted">${esc(t('u.extract_hint'))}</p>` : ''}
      <div class="modal-actions"><button class="btn" data-up="reveal">${esc(t('u.open_folder'))}</button>
      ${k.action !== 'reveal' ? `<button class="btn ${sig && sig.status === 'invalid' ? 'danger' : 'primary'}" data-up="run">${esc(t({ install: 'u.run_install', extract: 'u.run_extract', place: 'u.run_place' }[k.action]))}</button>` : ''}</div>`;
  }
  const msg = { installing: t('u.installing'), extracting: t('u.extracting'), installed: t('u.installed'),
    extracted: t('u.extracted', { p: k.result }), placed: t('u.placed', { p: k.result }), revealed: t('u.revealed', { p: k.result }),
    cancelled: t('err.cancelled'), error: errorText(k.error) }[k.stage] || '';
  const done = !UP_BUSY.includes(k.stage);
  return `<p class="${k.stage === 'error' ? 'form-error' : ''}">${esc(msg)}</p>
    <div class="modal-actions">${['extracted', 'placed', 'revealed', 'installed'].includes(k.stage) ? `<button class="btn" data-up="reveal">${esc(t('u.open_result'))}</button>` : ''}
    ${done ? `<button class="btn" data-up="back">${esc(t('u.back'))}</button><button class="btn primary" data-up="close">${esc(t('u.close'))}</button>` : ''}</div>`;
}
function upRender() {
  const root = $('#modal-root');
  const rel = upRelease();
  const asset = rel?.assets?.find(a => a.name === UP.asset);
  let body;
  if (UP.task && UP.task.stage !== 'idle') body = upTaskView();
  else if (UP.loading) body = `<p class="muted">${esc(t('u.loading'))}</p>`;
  else if (UP.error && !UP.releases.length) body = `<p class="form-error">${esc(UP.error)}</p><div class="modal-actions"><button class="btn" data-up="close">${esc(t('u.close'))}</button></div>`;
  else body = `
    ${UP.source === 'web' ? `<div class="warn">${esc(t('u.webmode'))}</div>` : ''}
    <div class="up-head"><span class="muted">${esc(t('d.current'))} <b class="mono">${esc(UP.item.version || t('unknown'))}</b></span>
      <div class="segmented" role="group">${[['stable', 'u.stable'], ['pre', 'u.pre']].map(([v, k]) => `<button data-up-channel="${v}" aria-pressed="${UP.channel === v}">${esc(t(k))}</button>`).join('')}</div></div>
    <h3 class="up-h">${esc(t('u.versions'))}</h3>${upReleaseRows()}
    ${rel ? `<h3 class="up-h">${esc(t('u.files'))}</h3>${upAssetRows()}
      ${rel.notes ? `<details style="margin-top:9px"><summary>${esc(t('d.notes'))}</summary><pre class="notes">${esc(rel.notes)}</pre></details>` : ''}` : ''}
    ${UP.error ? `<p class="form-error">${esc(UP.error)}</p>` : ''}
    <div class="modal-actions"><button class="btn" data-up="close">${esc(t('m.cancel'))}</button>
      ${rel ? `<button class="btn" data-url="${esc(rel.url)}">${esc(t('d.releases'))}</button>` : ''}
      <button class="btn" data-up="enqueue" ${asset ? '' : 'disabled'}>${esc(t('q.add_bg'))}</button>
      <button class="btn primary" data-up="start" ${asset ? '' : 'disabled'}>${esc(asset ? upActionLabel(asset.action) : t('u.act_reveal'))}</button></div>`;
  root.innerHTML = `<div class="overlay"><div class="modal wide" role="dialog" aria-modal="true" aria-label="${esc(t('u.title', { n: UP.item.name }))}">
    <h2>${esc(t('u.title', { n: UP.item.name }))}</h2>${body}</div></div>`;
  document.removeEventListener('keydown', upKey);
  document.addEventListener('keydown', upKey);
}

function upWatch() {
  clearInterval(UP.timer);
  UP.timer = setInterval(async () => {
    const task = await api.update_task();
    const before = UP.task?.stage;
    UP.task = task;
    if (before !== task.stage || UP_BUSY.includes(task.stage)) upRender();
    if (!UP_BUSY.includes(task.stage)) {
      clearInterval(UP.timer); UP.timer = null;
      if (['installed', 'extracted', 'placed'].includes(task.stage)) { await refresh(); poll(); }
    }
  }, 400);
}

document.addEventListener('change', async e => {
  if (!e.target.closest('#modal-root .modal.wide')) return;
  if (e.target.name === 'up-rel') upSelect(e.target.value);
  if (e.target.name === 'up-asset') { UP.asset = e.target.value; upRender(); }
});
document.addEventListener('click', async e => {
  const el = e.target.closest('#modal-root [data-up], #modal-root [data-up-channel]');
  if (!el) {
    if (e.target.classList?.contains('overlay') && $('#modal-root .modal.wide') && !UP_BUSY.includes(UP.task?.stage)) upClose();
    return;
  }
  const act = el.dataset.up;
  if (el.dataset.upChannel) {
    UP.channel = el.dataset.upChannel;
    upSelect(upBest() || upVisible()[0]?.tag || null);
    if (UP.item.id === '__apphub__') return;
    const r = await api.update_item(UP.item.id, { channel: UP.channel });
    if (report(r)) { await api.check_updates(false); await refresh(); poll(); }
    return;
  }
  if (act === 'close') upClose();
  if (act === 'showall') { UP.showAll = true; upRender(); }
  if (act === 'back') { UP.task = null; upRender(); }
  if (act === 'cancel') await api.cancel_update();
  if (act === 'reveal') report(await api.reveal_update());
  if (act === 'enqueue') {
    const spec = { item_id: UP.item.id, tag: UP.tag, asset: UP.asset };
    upClose();
    await startBatchQueue([spec], false);
    return;
  }
  if (act === 'start') {
    UP.error = '';
    const r = await api.start_update(UP.item.id, UP.tag, UP.asset);
    if (!r.ok) { UP.error = errorText(r.error); upRender(); return; }
    UP.task = await api.update_task(); upRender(); upWatch();
  }
  if (act === 'run') {
    const r = await api.run_update();
    if (!r.ok) { UP.error = errorText(r.error); }
    UP.task = await api.update_task(); upRender(); upWatch();
  }
});
