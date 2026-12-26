'use strict';
/* 配色方案：每組都有淺色與深色，強調色可由使用者覆寫。 */
const PALETTES = {
  paper: {
    light: { bg: '#f3f2ee', surface: '#ffffff', 'surface-2': '#f8f7f3', hover: '#efede7', line: '#e3dfd6', text: '#211f1b', muted: '#6b655b', faint: '#968f82', accent: '#c8591f' },
    dark: { bg: '#141311', surface: '#1e1c19', 'surface-2': '#25231f', hover: '#2c2924', line: '#35322c', text: '#f0ede6', muted: '#aba496', faint: '#80796d', accent: '#eb8342' },
  },
  slate: {
    light: { bg: '#eef2f7', surface: '#ffffff', 'surface-2': '#f6f8fb', hover: '#e8edf4', line: '#dae1ea', text: '#16202c', muted: '#566577', faint: '#8795a6', accent: '#2f65d4' },
    dark: { bg: '#0f141b', surface: '#171e27', 'surface-2': '#1e2631', hover: '#242e3b', line: '#2d3847', text: '#e9eef5', muted: '#9dabbc', faint: '#718092', accent: '#6b9cf5' },
  },
  forest: {
    light: { bg: '#eef3ee', surface: '#ffffff', 'surface-2': '#f5f8f5', hover: '#e6eee6', line: '#d8e2d7', text: '#19261b', muted: '#576959', faint: '#859686', accent: '#287d52' },
    dark: { bg: '#0f1511', surface: '#17201a', 'surface-2': '#1d2821', hover: '#243128', line: '#2d3b31', text: '#e8f1e9', muted: '#9db09f', faint: '#728575', accent: '#5cc78d' },
  },
  sakura: {
    light: { bg: '#f7f0f3', surface: '#ffffff', 'surface-2': '#fbf6f8', hover: '#f3e7ec', line: '#eadbe1', text: '#2c1f24', muted: '#756068', faint: '#a08b93', accent: '#c5426d' },
    dark: { bg: '#171114', surface: '#221a1e', 'surface-2': '#292024', hover: '#31262c', line: '#3d2f36', text: '#f3e9ed', muted: '#baa7ae', faint: '#8e7b82', accent: '#f178a0' },
  },
  ocean: {
    light: { bg: '#ecf3f5', surface: '#ffffff', 'surface-2': '#f3f9fa', hover: '#e3eff1', line: '#d4e3e6', text: '#13272b', muted: '#526b70', faint: '#81979c', accent: '#0d7f8e' },
    dark: { bg: '#0d1518', surface: '#141f23', 'surface-2': '#1a272c', hover: '#213136', line: '#293b41', text: '#e4f0f2', muted: '#95adb2', faint: '#6c8489', accent: '#48c4d2' },
  },
  graphite: {
    light: { bg: '#f0f1f3', surface: '#ffffff', 'surface-2': '#f7f8f9', hover: '#eaecf0', line: '#dfe2e6', text: '#18191b', muted: '#60646c', faint: '#8d929c', accent: '#363940' },
    dark: { bg: '#101113', surface: '#191b1e', 'surface-2': '#212327', hover: '#292c31', line: '#33373d', text: '#ededef', muted: '#a5a8b0', faint: '#797d86', accent: '#d6d9e0' },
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
  try {
    if (localStorage.getItem('apphub-sidebar') === 'collapsed') {
      document.documentElement.dataset.sidebar = 'collapsed';
    }
  } catch (e) {}
})();
