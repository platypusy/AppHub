'use strict';
/* 配色方案：每組都有淺色與深色，強調色可由使用者覆寫。 */
const PALETTES = {
  paper: {
    light: { bg: '#f4f3ef', surface: '#ffffff', 'surface-2': '#f8f7f4', hover: '#f0eee8', line: '#e4e1d9', text: '#24221e', muted: '#6f6a60', faint: '#979184', accent: '#c8591f' },
    dark: { bg: '#171614', surface: '#211f1c', 'surface-2': '#272522', hover: '#2c2a26', line: '#36332e', text: '#edeae3', muted: '#aaa497', faint: '#827c70', accent: '#e9803f' },
  },
  slate: {
    light: { bg: '#eff2f6', surface: '#ffffff', 'surface-2': '#f6f8fa', hover: '#e9edf2', line: '#dce2e9', text: '#1c2530', muted: '#5c6a7a', faint: '#8996a5', accent: '#3b67c9' },
    dark: { bg: '#12161c', surface: '#1a2028', 'surface-2': '#20272f', hover: '#262e38', line: '#2f3843', text: '#e6ebf1', muted: '#9fadbc', faint: '#75838f', accent: '#79a2f2' },
  },
  forest: {
    light: { bg: '#eff3ee', surface: '#ffffff', 'surface-2': '#f6f8f4', hover: '#e8eee5', line: '#dbe3d7', text: '#1e291f', muted: '#5d6d5e', faint: '#8a988a', accent: '#2f7d54' },
    dark: { bg: '#121713', surface: '#1a211b', 'surface-2': '#202820', hover: '#262f27', line: '#303a31', text: '#e6eee6', muted: '#a0b0a1', faint: '#778678', accent: '#66c591' },
  },
  sakura: {
    light: { bg: '#f8f1f3', surface: '#ffffff', 'surface-2': '#fbf6f7', hover: '#f4e9ec', line: '#ecdde1', text: '#2e2226', muted: '#77626a', faint: '#a18e95', accent: '#c6456f' },
    dark: { bg: '#1a1416', surface: '#241c1f', 'surface-2': '#2a2125', hover: '#32272b', line: '#3d3035', text: '#f2e8eb', muted: '#bba8af', faint: '#8f7c83', accent: '#f0799f' },
  },
  ocean: {
    light: { bg: '#edf4f5', surface: '#ffffff', 'surface-2': '#f4f9f9', hover: '#e5f0f1', line: '#d6e4e6', text: '#172a2e', muted: '#566e73', faint: '#84999d', accent: '#0f7f8c' },
    dark: { bg: '#0f1719', surface: '#162124', 'surface-2': '#1b282b', hover: '#213034', line: '#2a3b3f', text: '#e2eef0', muted: '#98aeb2', faint: '#6f868a', accent: '#4cc3d0' },
  },
  graphite: {
    light: { bg: '#f1f1f1', surface: '#ffffff', 'surface-2': '#f7f7f7', hover: '#ececec', line: '#e0e0e0', text: '#1f1f1f', muted: '#666666', faint: '#919191', accent: '#3d3d3d' },
    dark: { bg: '#121212', surface: '#1c1c1c', 'surface-2': '#232323', hover: '#2a2a2a', line: '#343434', text: '#ececec', muted: '#a8a8a8', faint: '#7d7d7d', accent: '#d6d6d6' },
  },
};

function resolveMode(mode) {
  if (mode === 'light' || mode === 'dark') return mode;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
function onAccentColor(hex) {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return (1.05 / (lum + 0.05)) >= ((lum + 0.05) / 0.05) ? '#ffffff' : '#141414';
}
function applyTheme(settings) {
  const s = settings || {};
  const root = document.documentElement;
  const mode = resolveMode(s.mode);
  const tokens = (PALETTES[s.palette] || PALETTES.paper)[mode];
  for (const [k, v] of Object.entries(tokens)) root.style.setProperty('--' + k, v);
  const accent = /^#[0-9a-f]{6}$/i.test(s.accent || '') ? s.accent : tokens.accent;
  root.style.setProperty('--accent', accent);
  root.style.setProperty('--on-accent', onAccentColor(accent));
  root.dataset.mode = mode;
  root.dataset.density = s.density === 'compact' ? 'compact' : 'comfortable';
  root.style.zoom = String((Number(s.font_scale) || 100) / 100);
  try { localStorage.setItem('apphub-theme', JSON.stringify(s)); } catch (e) { /* 僅用於避免啟動閃爍 */ }
}
(function () {
  let cached = null;
  try { cached = JSON.parse(localStorage.getItem('apphub-theme')); } catch (e) { cached = null; }
  applyTheme(cached || {});
})();
