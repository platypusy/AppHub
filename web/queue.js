'use strict';
/* 後台批次更新：確認要更新的軟體清單、背景排隊下載驗證、即時進度檢視與收起到托盤。 */
const Q = {
  state: { running: false, total: 0, done: 0, percent: 0, counts: { completed: 0, ready: 0, failed: 0, cancelled: 0, active: 0, queued: 0 }, items: [] },
  mode: '', // '' | 'confirm' | 'progress'
  selected: new Set(),
  timer: null,
  wasRunning: false,
};

function updatableGithubApps() {
  return S.items.filter(x => !x.hidden && !x.missing && x.repo && x.status === 'update');
}

function queueModeLabel(item) {
  const isInstaller = item.source === 'registry' || item.source === 'appx';
  return t(isInstaller ? 'q.mode_installer' : 'q.mode_portable');
}

function renderQueueBar() {
  const bar = $('#queue-bar');
  const btn = $('#bg-update');
  const q = Q.state;
  const updatable = updatableGithubApps();

  if (btn) {
    const lbl = $('#bg-update-label') || btn;
    if (q.running) {
      btn.hidden = false;
      lbl.textContent = t('q.btn_running', { p: q.percent });
      btn.className = 'btn primary has-ico';
    } else if (q.counts?.ready) {
      btn.hidden = false;
      lbl.textContent = t('q.btn_ready', { n: q.counts.ready });
      btn.className = 'btn primary has-ico';
    } else if (updatable.length) {
      btn.hidden = false;
      lbl.textContent = t('q.btn_batch', { n: updatable.length });
      btn.className = 'btn has-ico';
    } else {
      btn.hidden = true;
    }
  }

  if (!bar) return;
  if (!q.total) {
    bar.hidden = true;
    bar.innerHTML = '';
    return;
  }
  bar.hidden = false;
  const active = q.items.find(e => ['resolving', 'downloading', 'verifying', 'extracting', 'installing'].includes(e.stage));
  let summary = '';
  if (q.running) {
    summary = t('q.bar_running', { d: q.done, t: q.total, p: q.percent }) + (active ? ` · ${active.name}` : '');
  } else if (q.counts.ready) {
    summary = t('q.bar_ready', { c: q.counts.completed, r: q.counts.ready });
  } else if (q.counts.failed) {
    summary = t('q.bar_err', { c: q.counts.completed, f: q.counts.failed });
  } else {
    summary = t('q.bar_done', { c: q.counts.completed });
  }
  bar.innerHTML = `
    <div class="qbar-left">
      <span class="qbar-text">${esc(summary)}</span>
      ${q.running ? `<span class="qbar-prog"><i style="width:${q.percent}%"></i></span>` : ''}
    </div>
    <div class="qbar-actions">
      <button class="btn small ${q.counts.ready ? 'primary' : ''}" data-q="open">${esc(t(q.counts.ready ? 'q.view_install' : 'q.view'))}</button>
      ${q.running ? `<button class="btn small" data-q="tray">${esc(t('q.to_tray'))}</button>` : `<button class="btn small" data-q="clear">${esc(t('q.clear'))}</button>`}
    </div>`;
}

function openBatchUpdateModal() {
  const list = updatableGithubApps();
  if (!list.length) {
    if (Q.state.total) { openQueueModal(); return; }
    toast(t('q.noupdate'));
    return;
  }
  Q.mode = 'confirm';
  Q.selected = new Set(list.map(x => x.id));
  renderQueueModal();
}

function openQueueModal() {
  Q.mode = 'progress';
  renderQueueModal();
  syncQueueState();
}
window.openQueueModal = openQueueModal;

function closeQueueModal() {
  Q.mode = '';
  $('#modal-root').innerHTML = '';
  document.removeEventListener('keydown', qKey);
}
function qKey(e) { if (e.key === 'Escape') closeQueueModal(); }

function qStageText(e) {
  if (e.stage === 'downloading') {
    return e.total ? `${t('q.st_downloading')} ${e.percent}% (${upSize(e.received)} / ${upSize(e.total)})`
      : `${t('q.st_downloading')} ${upSize(e.received)}`;
  }
  if (e.stage === 'ready') return t(e.action === 'install' ? 'q.st_ready_install' : 'q.st_ready_reveal');
  if (e.stage === 'error') return errorText(e.error);
  return t('q.st_' + e.stage);
}

function qBadgeClass(stage) {
  if (['extracted', 'placed', 'installed', 'revealed'].includes(stage)) return 'current';
  if (stage === 'ready') return 'update';
  if (['downloading', 'resolving', 'verifying', 'extracting', 'installing'].includes(stage)) return 'ahead';
  if (stage === 'error') return 'missing';
  return '';
}

function qSigNote(e) {
  if (e.stage !== 'ready') return '';
  const parts = [];
  parts.push(e.hash === 'verified' ? t('u.hash_ok') : t('u.hash_none'));
  if (e.signature) {
    if (e.signature.status === 'valid') parts.push(t('u.sig_ok', { s: e.signature.signer || '—' }));
    else if (e.signature.status === 'unsigned') parts.push(t('u.sig_none'));
    else parts.push(t('u.sig_bad'));
  }
  return `<div class="q-sub">${esc(parts.join(' · '))}</div>`;
}

function renderQueueModal() {
  if (!Q.mode) return;
  const root = $('#modal-root');
  if (Q.mode === 'confirm') {
    const list = updatableGithubApps();
    const count = list.filter(x => Q.selected.has(x.id)).length;
    root.innerHTML = `<div class="overlay"><div class="modal wide q-modal" role="dialog" aria-modal="true" aria-label="${esc(t('q.confirm_title'))}">
      <h2>${esc(t('q.confirm_title'))}</h2>
      <p>${esc(t('q.confirm_desc'))}</p>
      <div class="q-toolbar">
        <span class="muted">${esc(t('q.selected_count', { n: count, t: list.length }))}</span>
        <div class="btn-row" style="margin-top:0">
          <button class="btn small" data-q="all">${esc(t('q.select_all'))}</button>
          <button class="btn small" data-q="none">${esc(t('q.select_none'))}</button>
        </div>
      </div>
      <div class="rel-list q-list">${list.map(x => `<label class="rel-row q-pick ${Q.selected.has(x.id) ? 'on' : ''}">
        <input type="checkbox" data-q-check="${esc(x.id)}" ${Q.selected.has(x.id) ? 'checked' : ''}>
        <span class="rel-main"><b>${esc(x.name)}</b> <span class="mono muted">${esc(x.version || '?')} → ${esc(x.latest)}</span></span>
        <span class="rel-badges"><span class="pill">${esc(queueModeLabel(x))}</span></span>
        <span></span>
      </label>`).join('')}</div>
      <div class="modal-actions">
        <button class="btn" data-q="close">${esc(t('m.cancel'))}</button>
        <button class="btn" data-q="start" ${count ? '' : 'disabled'}>${esc(t('q.start'))}</button>
        <button class="btn primary" data-q="start-tray" ${count ? '' : 'disabled'}>${esc(t('q.start_tray'))}</button>
      </div>
    </div></div>`;
  } else {
    const q = Q.state;
    root.innerHTML = `<div class="overlay"><div class="modal wide q-modal" role="dialog" aria-modal="true" aria-label="${esc(t('q.progress_title'))}">
      <h2>${esc(t('q.progress_title'))}</h2>
      ${q.total ? `
        <div class="up-head">
          <span>${esc(q.running ? t('q.bar_running', { d: q.done, t: q.total, p: q.percent }) : t('q.summary', { c: q.counts.completed, r: q.counts.ready, f: q.counts.failed }))}</span>
          <span class="mono muted">${q.percent}%</span>
        </div>
        <div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${q.percent}"><i style="width:${q.percent}%"></i></div>
        <div class="rel-list q-list" style="margin-top:10px">${q.items.map(e => {
          const busy = ['queued', 'resolving', 'downloading'].includes(e.stage);
          const done = ['extracted', 'placed', 'installed', 'revealed'].includes(e.stage);
          const badSig = e.signature && e.signature.status === 'invalid';
          return `<div class="q-item">
            <div class="q-item-top">
              <div class="q-item-info">
                <b>${esc(e.name)}</b>${e.tag ? ` <span class="mono muted">${esc(e.tag)}</span>` : ''}
                <div class="q-sub ${e.stage === 'error' ? 'form-error' : ''}">${esc(qStageText(e))}</div>
                ${qSigNote(e)}
              </div>
              <div class="q-item-acts">
                <span class="pill ${qBadgeClass(e.stage)}">${esc(t('q.pill_' + e.stage))}</span>
                ${e.stage === 'ready' && e.action === 'install' ? `<button class="btn small ${badSig ? 'danger' : 'primary'}" data-q-run="${esc(e.item_id)}">${esc(t('u.run_install'))}</button>` : ''}
                ${e.stage === 'ready' || done ? `<button class="btn small" data-q-reveal="${esc(e.item_id)}">${esc(t('u.open_result'))}</button>` : ''}
                ${busy ? `<button class="btn small" data-q-cancel="${esc(e.item_id)}">${esc(t('m.cancel'))}</button>` : ''}
              </div>
            </div>
            ${e.stage === 'downloading' ? `<div class="progress thin"><i style="width:${e.total ? e.percent : 30}%"></i></div>` : ''}
          </div>`;
        }).join('')}</div>
      ` : `<div class="empty small-empty">${esc(t('q.empty'))}</div>`}
      <div class="modal-actions">
        ${q.running ? `<button class="btn" data-q="cancel-all">${esc(t('q.cancel_all'))}</button><button class="btn primary" data-q="tray">${esc(t('q.to_tray'))}</button>`
          : `${q.total ? `<button class="btn" data-q="clear">${esc(t('q.clear'))}</button>` : ''}<button class="btn primary" data-q="close">${esc(t('u.close'))}</button>`}
      </div>
    </div></div>`;
  }
  document.removeEventListener('keydown', qKey);
  document.addEventListener('keydown', qKey);
}

async function syncQueueState(force = false) {
  if (!api?.queue_state) return;
  if (!force && document.hidden) return;
  const st = await api.queue_state();
  const finishedNow = Q.wasRunning && !st.running;
  Q.wasRunning = !!st.running;
  Q.state = st;
  renderQueueBar();
  if (Q.mode === 'progress') renderQueueModal();
  if (finishedNow) { await refresh(); poll(); }
  const active = st.running || st.items.some(e => e.stage === 'installing');
  if (active && !Q.timer) {
    Q.timer = setInterval(syncQueueState, 700);
  } else if (!active && Q.timer) {
    clearInterval(Q.timer);
    Q.timer = null;
  }
}

async function startBatchQueue(specs, hideAfter = false) {
  const r = await api.enqueue_updates(specs);
  if (!report(r)) return;
  Q.state = r.queue || Q.state;
  Q.wasRunning = !!Q.state.running;
  renderQueueBar();
  if (!Q.timer) Q.timer = setInterval(syncQueueState, 700);
  if (hideAfter) {
    closeQueueModal();
    await api.hide_to_tray(true);
  } else {
    openQueueModal();
  }
}

document.addEventListener('change', e => {
  const id = e.target.dataset?.qCheck;
  if (!id) return;
  if (e.target.checked) Q.selected.add(id); else Q.selected.delete(id);
  renderQueueModal();
});

document.addEventListener('click', async e => {
  const el = e.target.closest('[data-q], [data-q-run], [data-q-reveal], [data-q-cancel]');
  if (!el) {
    if (e.target.classList?.contains('overlay') && $('#modal-root .q-modal')) closeQueueModal();
    return;
  }
  if (el.dataset.qRun) {
    if (report(await api.run_queue_item(el.dataset.qRun))) syncQueueState();
    return;
  }
  if (el.dataset.qReveal) {
    report(await api.reveal_queue_item(el.dataset.qReveal));
    return;
  }
  if (el.dataset.qCancel) {
    await api.cancel_queue(el.dataset.qCancel);
    syncQueueState();
    return;
  }
  const act = el.dataset.q;
  if (act === 'close') closeQueueModal();
  if (act === 'open') openQueueModal();
  if (act === 'all') { Q.selected = new Set(updatableGithubApps().map(x => x.id)); renderQueueModal(); }
  if (act === 'none') { Q.selected.clear(); renderQueueModal(); }
  if (act === 'start' || act === 'start-tray') {
    const specs = [...Q.selected].map(id => ({ item_id: id }));
    if (specs.length) await startBatchQueue(specs, act === 'start-tray');
  }
  if (act === 'tray') { closeQueueModal(); await api.hide_to_tray(true); }
  if (act === 'cancel-all') { await api.cancel_queue(null); syncQueueState(); }
  if (act === 'clear') { await api.clear_queue(); syncQueueState(); }
});
