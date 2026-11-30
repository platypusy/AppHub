'use strict';
/* 設定頁的「下載位置」：自訂資料夾，切換時可選擇把 AppHub 下載過的檔案一起搬過去。 */
const DL = { info: null, timer: null };
const dlSize = n => n >= 1073741824 ? `${(n / 1073741824).toFixed(2)} GB` : n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.round((n || 0) / 1024)} KB`;

function downloadSettingsHtml() {
  const i = DL.info;
  const m = i?.migration;
  const busy = !!m?.running;
  const stats = !i ? '' : busy ? t('s.dlmigrating', { d: m.done, t: m.total })
    : i.count ? t('s.dlstats', { n: i.count, s: dlSize(i.bytes) }) : t('s.dlnone');
  return `<div class="settings-group"><h2>${esc(t('s.downloads'))}</h2><div class="settings-card">
    <div class="setting stack"><div class="setting-text"><div class="setting-name">${esc(t('s.dldir'))}${i?.is_default ? ` <span class="pill">${esc(t('s.dldefault'))}</span>` : ''}</div>
      <div class="setting-desc">${esc(t('s.dldesc'))}</div></div>
      <div class="path-box mono dl-path">${esc(i?.path || '…')}</div>
      <div class="dl-row"><span class="muted">${esc(stats)}</span>
        <span class="btn-row" style="margin-top:0"><button class="btn small" data-dl="open" ${busy ? 'disabled' : ''}>${esc(t('s.dlopen'))}</button>
        <button class="btn small" data-dl="change" ${busy ? 'disabled' : ''}>${esc(t('s.dlchange'))}</button>
        ${i && !i.is_default ? `<button class="btn small" data-dl="reset" ${busy ? 'disabled' : ''}>${esc(t('s.dlreset'))}</button>` : ''}</span></div>
      ${busy ? `<div class="progress"><i style="width:${m.total ? Math.round(m.done / m.total * 100) : 0}%"></i></div>` : ''}
    </div></div></div>`;
}

async function loadDownloadInfo() {
  DL.info = await api.download_info();
  if (S.page === 'settings') renderSettings();
  if (DL.info.migration.running) dlWatch();
}

function dlWatch() {
  clearInterval(DL.timer);
  DL.timer = setInterval(async () => {
    DL.info = await api.download_info();
    if (S.page === 'settings') renderSettings();
    const m = DL.info.migration;
    if (!m.running) {
      clearInterval(DL.timer); DL.timer = null;
      if (m.failed) toast(t('t.dlfailed', { n: m.failed }), true);
      else if (m.total) toast(t('t.dlmoved', { n: m.moved }));
    }
  }, 400);
}

async function dlApply(path, migrate) {
  const r = await api.set_download_dir(path, migrate);
  if (r.ok) {
    DL.info = r.info;
    renderSettings();
    if (r.info.migration.running) dlWatch(); else toast(t('t.dlchanged'));
  }
  return r;
}

function dlConfirm(path, label) {
  const i = DL.info;
  if (!i.count_here) return dlApply(path, false).then(r => report(r));
  modal({ title: t('m.dltitle'), text: `${t('m.dltext', { p: label })}\n${t('m.dlmove', { n: i.count_here, s: dlSize(i.bytes_here) })}`,
    submit: t('m.dlmovebtn'), onSubmit: () => dlApply(path, true) });
  const actions = document.querySelector('#modal-root .modal-actions');
  const only = document.createElement('button');
  only.type = 'button';
  only.className = 'btn';
  only.textContent = t('m.dlonly');
  only.addEventListener('click', async () => {
    const r = await dlApply(path, false);
    if (r.ok) document.querySelector('#modal-root').innerHTML = '';
    else document.querySelector('#modal-root .form-error').textContent = errorText(r.error);
  });
  actions.insertBefore(only, actions.lastElementChild);
}

async function downloadAction(action) {
  if (!DL.info) await loadDownloadInfo();
  if (action === 'open') report(await api.open_download_dir());
  if (action === 'reset') dlConfirm('', DL.info.default);
  if (action === 'change') {
    const picked = await api.pick_download_dir();
    if (picked) dlConfirm(picked, picked);
  }
}
