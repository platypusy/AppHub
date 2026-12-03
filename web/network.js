'use strict';
/* 設定頁的「網路」：系統代理、直接連線或自訂 HTTP / SOCKS5 代理，並可先測試再儲存。 */
const NET = { info: null, mode: null, result: null, testing: false };

function networkSettingsHtml() {
  const i = NET.info;
  const mode = NET.mode || i?.mode || 'system';
  const r = NET.result;
  const resultLine = NET.testing ? `<p class="muted net-result">${esc(t('s.testing'))}</p>`
    : !r ? '' : r.ok ? `<p class="net-result ok-text">${esc(t('s.testok', { a: r.api_ms, w: r.web_ms, r: r.remaining ?? '?', l: r.limit ?? '?' }))}</p>`
      : `<p class="net-result form-error">${esc(errorText(r.error))}</p>`;
  const detected = i?.system_proxy ? t('s.proxydetected', { p: i.system_proxy }) : t('s.proxydirect');
  return `<div class="settings-group"><h2>${esc(t('s.network'))}</h2><div class="settings-card">
    <div class="setting stack"><div class="setting-row"><div class="setting-text"><div class="setting-name">${esc(t('s.proxy'))}</div>
      <div class="setting-desc">${esc(t('s.proxydesc'))}</div></div>
      <div class="segmented" role="group">${[['system', 's.proxysystem'], ['none', 's.proxynone'], ['custom', 's.proxycustom']].map(([v, k]) =>
        `<button data-net-mode="${v}" aria-pressed="${mode === v}">${esc(t(k))}</button>`).join('')}</div></div>
      ${mode === 'system' ? `<p class="muted net-note">${esc(detected)}</p>` : ''}
      ${mode === 'custom' ? `<div class="net-form">
        <label class="field"><span>${esc(t('s.proxyurl'))}</span><input id="net-url" value="${esc(i?.mode === 'custom' ? i.url : '')}" placeholder="${esc(t('s.proxyhint'))}" spellcheck="false" autocomplete="off"></label>
        <div class="net-two"><label class="field"><span>${esc(t('s.proxyuser'))}</span><input id="net-user" value="${esc(i?.mode === 'custom' ? i.user : '')}" spellcheck="false" autocomplete="off"></label>
        <label class="field"><span>${esc(t('s.proxypass'))}</span><input id="net-pass" type="password" placeholder="${esc(i?.has_password ? t('s.proxypasskeep') : '')}" autocomplete="off"></label></div>
      </div>` : ''}
      <div class="btn-row"><button class="btn small" data-net="test" ${NET.testing ? 'disabled' : ''}>${esc(t('s.proxytest'))}</button>
        ${mode === 'custom' ? `<button class="btn small primary" data-net="save">${esc(t('s.proxysave'))}</button>` : ''}</div>
      ${resultLine}
    </div></div></div>`;
}

async function loadNetworkInfo() {
  NET.info = await api.network_info();
  NET.mode = null;
  NET.result = null;
  if (S.page === 'settings') renderSettings();
}

function netDraft(mode) {
  if (mode !== 'custom') return { mode };
  return { mode, url: $('#net-url')?.value || '', user: $('#net-user')?.value || '', password: $('#net-pass')?.value || '' };
}

async function networkAction(action, mode) {
  if (mode) {
    NET.mode = mode;
    NET.result = null;
    if (mode !== 'custom') {
      const r = await api.set_proxy({ mode });
      if (report(r)) { NET.info = r.info; NET.mode = null; toast(t('t.proxysaved')); }
    }
    renderSettings();
    return;
  }
  const current = NET.mode || NET.info?.mode || 'system';
  const draft = netDraft(current);
  if (action === 'test') {
    NET.testing = true; NET.result = null; renderSettings();
    if (current === 'custom') { $('#net-url').value = draft.url; $('#net-user').value = draft.user; }
    NET.result = await api.test_proxy(draft);
    NET.testing = false;
    const keep = current === 'custom' ? draft : null;
    renderSettings();
    if (keep) { $('#net-url').value = keep.url; $('#net-user').value = keep.user; $('#net-pass').value = keep.password; }
  }
  if (action === 'save') {
    const r = await api.set_proxy(draft);
    if (report(r)) { NET.info = r.info; NET.mode = null; NET.result = null; toast(t('t.proxysaved')); renderSettings(); }
  }
}
