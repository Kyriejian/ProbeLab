import type { AppearanceSettings } from './types';

export type ThemeMode = 'light' | 'dark' | 'system';

export interface ThemePreset {
  id: string;
  name: string;
  desc: string;
  recommendedMode: 'light' | 'dark';
  accent: string;
  surfaceTint: AppearanceSettings['surface_tint'];
  customBg: string;
  swatches: [string, string, string];
}

export const THEME_PRESETS: ThemePreset[] = [
  {
    id: 'percho',
    name: '中性墨黑',
    desc: '高对比中性白底与墨黑强调，默认科研工作台风格',
    recommendedMode: 'light',
    accent: '#18181b',
    surfaceTint: 'pure',
    customBg: '#ffffff',
    swatches: ['#ffffff', '#f4f4f5', '#18181b'],
  },
  {
    id: 'warm',
    name: '柔和暖白',
    desc: '低蓝光暖灰底色，适合长时间文献阅读',
    recommendedMode: 'light',
    accent: '#9a3412',
    surfaceTint: 'warm',
    customBg: '#fbfaf6',
    swatches: ['#fbfaf6', '#f2efe7', '#9a3412'],
  },
  {
    id: 'indigo',
    name: '冷灰靛蓝',
    desc: '冷白中性灰配深靛蓝强调色',
    recommendedMode: 'light',
    accent: '#3730a3',
    surfaceTint: 'soft',
    customBg: '#f9fafb',
    swatches: ['#f9fafb', '#eef2ff', '#3730a3'],
  },
  {
    id: 'emerald',
    name: '深林青绿',
    desc: '中性白底配深绿强调，适合生科与环境分析',
    recommendedMode: 'light',
    accent: '#047857',
    surfaceTint: 'pure',
    customBg: '#ffffff',
    swatches: ['#ffffff', '#ecfdf5', '#047857'],
  },
  {
    id: 'ocean',
    name: '板岩蓝灰',
    desc: '冷灰底色配沉稳蓝色强调',
    recommendedMode: 'light',
    accent: '#0369a1',
    surfaceTint: 'soft',
    customBg: '#f8fafc',
    swatches: ['#f8fafc', '#e0f2fe', '#0369a1'],
  },
  {
    id: 'obsidian',
    name: '中性石墨',
    desc: '低眩光深灰背景，适合夜间代码与实验分析',
    recommendedMode: 'dark',
    accent: '#3b82f6',
    surfaceTint: 'pure',
    customBg: '#0f1115',
    swatches: ['#0f1115', '#1c1f26', '#3b82f6'],
  },
];

export const ACCENT_SWATCHES = [
  { label: '墨黑', color: '#18181b' },
  { label: '石板蓝', color: '#1d4ed8' },
  { label: '深海蓝', color: '#0369a1' },
  { label: '深靛蓝', color: '#3730a3' },
  { label: '深林绿', color: '#047857' },
  { label: '青碧色', color: '#0f766e' },
  { label: '赭石棕', color: '#9a3412' },
  { label: '暗酒红', color: '#be123c' },
];

export const DEFAULT_APPEARANCE: AppearanceSettings = {
  preset: 'percho',
  accent_color: '#18181b',
  surface_tint: 'pure',
  custom_bg: '#ffffff',
  font_scale: 'normal',
  splash_enabled: false,
  brand_name: 'ProbeLab',
  hero_slogan: '严谨、可复现的科研工作台',
};

const APPEARANCE_STORAGE_KEY = 'probelab-appearance-v2';
const LEGACY_APPEARANCE_STORAGE_KEY = 'deeplab-appearance-v2';
const THEME_MODE_STORAGE_KEY = 'probelab-theme-mode-v2';
const LEGACY_THEME_MODE_STORAGE_KEY = 'deeplab-theme-mode-v2';

export function loadStoredAppearance(): { mode: ThemeMode; appearance: AppearanceSettings } {
  let mode: ThemeMode = 'light';
  let appearance: AppearanceSettings = { ...DEFAULT_APPEARANCE };
  try {
    const savedMode = localStorage.getItem(THEME_MODE_STORAGE_KEY) || localStorage.getItem(LEGACY_THEME_MODE_STORAGE_KEY);
    if (savedMode === 'light' || savedMode === 'dark' || savedMode === 'system') {
      mode = savedMode;
    }
    const raw = localStorage.getItem(APPEARANCE_STORAGE_KEY) || localStorage.getItem(LEGACY_APPEARANCE_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      appearance = { ...DEFAULT_APPEARANCE, ...parsed };
      // Smoothly migrate old default brand name to ProbeLab
      if (!localStorage.getItem(APPEARANCE_STORAGE_KEY) && appearance.brand_name === 'DeepLab') {
        appearance.brand_name = 'ProbeLab';
      }
      // Migrate legacy empty slogan if unmodified
      if (appearance.hero_slogan === '做你所想，严谨致知') {
        appearance.hero_slogan = DEFAULT_APPEARANCE.hero_slogan;
      }
    }
  } catch {
    // ignore storage parse failures
  }
  return { mode, appearance };
}

export function saveStoredAppearance(mode: ThemeMode, appearance: AppearanceSettings): void {
  try {
    localStorage.setItem(THEME_MODE_STORAGE_KEY, mode);
    localStorage.setItem(APPEARANCE_STORAGE_KEY, JSON.stringify(appearance));
    const isDark = resolveIsDark(mode);
    localStorage.setItem('deeplab-theme', isDark ? 'dark' : 'light');
  } catch {
    // ignore
  }
}

export function resolveIsDark(mode: ThemeMode): boolean {
  if (mode === 'dark') return true;
  if (mode === 'light') return false;
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches;
}

function hexToRgb(hex: string): [number, number, number] {
  const clean = (hex || '').replace('#', '').trim();
  if (clean.length === 3) {
    return [
      parseInt(clean[0] + clean[0], 16) || 24,
      parseInt(clean[1] + clean[1], 16) || 24,
      parseInt(clean[2] + clean[2], 16) || 27,
    ];
  }
  if (clean.length === 6) {
    return [
      parseInt(clean.slice(0, 2), 16) || 24,
      parseInt(clean.slice(2, 4), 16) || 24,
      parseInt(clean.slice(4, 6), 16) || 27,
    ];
  }
  return [24, 24, 27];
}

function rgbToHex(r: number, g: number, b: number): string {
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)));
  return (
    '#' +
    [clamp(r), clamp(g), clamp(b)]
      .map((v) => v.toString(16).padStart(2, '0'))
      .join('')
  );
}

function mixRgb(a: [number, number, number], b: [number, number, number], ratio: number): string {
  return rgbToHex(
    a[0] * (1 - ratio) + b[0] * ratio,
    a[1] * (1 - ratio) + b[1] * ratio,
    a[2] * (1 - ratio) + b[2] * ratio,
  );
}

function relativeLuminance([r, g, b]: [number, number, number]): number {
  const chan = (c: number) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b);
}

export function applyAppearanceToDOM(mode: ThemeMode, appearance: AppearanceSettings): boolean {
  const isDark = resolveIsDark(mode);
  const root = document.documentElement;
  root.classList.add('dl-switching');
  root.classList.toggle('dark', isDark);
  root.classList.toggle('light', !isDark);
  root.style.colorScheme = isDark ? 'dark' : 'light';

  // Font scale (drives rem across all views cleanly)
  const basePx =
    appearance.font_scale === 'compact'
      ? '14px'
      : appearance.font_scale === 'comfortable'
        ? '16px'
        : '15px';
  root.style.fontSize = basePx;
  root.style.setProperty('--dl-base-font', basePx);

  // Resolve effective accent (ensure sufficient contrast in dark/light modes)
  let rawAccent = appearance.accent_color || '#18181b';
  const rawRgb = hexToRgb(rawAccent);
  const rawLum = relativeLuminance(rawRgb);
  if (isDark && rawLum < 0.08) {
    rawAccent = '#f4f4f5';
  } else if (!isDark && rawLum > 0.85) {
    rawAccent = '#18181b';
  }
  const accRgb = hexToRgb(rawAccent);
  const accLum = relativeLuminance(accRgb);
  const accentFg = accLum > 0.42 ? '#111827' : '#ffffff';

  // Resolve canvas & surface colors
  let bg = '#ffffff';
  let sidebar = '#fafafa';
  let card = '#ffffff';
  let subtle = '#f4f4f5';
  let hover = 'rgba(0, 0, 0, 0.045)';

  if (!isDark) {
    if (appearance.surface_tint === 'warm') {
      bg = '#fbfaf6';
      sidebar = '#f6f4ee';
      card = '#ffffff';
      subtle = '#f1eee6';
    } else if (appearance.surface_tint === 'soft') {
      bg = '#f8f9fb';
      sidebar = '#f3f4f7';
      card = '#ffffff';
      subtle = '#eef0f4';
    } else if (appearance.surface_tint === 'custom' && appearance.custom_bg) {
      const cRgb = hexToRgb(appearance.custom_bg);
      bg = appearance.custom_bg;
      sidebar = mixRgb(cRgb, [0, 0, 0], 0.025);
      card = mixRgb(cRgb, [255, 255, 255], 0.55);
      subtle = mixRgb(cRgb, [0, 0, 0], 0.045);
    }
  } else {
    if (appearance.surface_tint === 'warm') {
      bg = '#121110';
      sidebar = '#171614';
      card = '#1c1a18';
      subtle = '#24221f';
    } else if (appearance.surface_tint === 'custom' && appearance.custom_bg && relativeLuminance(hexToRgb(appearance.custom_bg)) < 0.2) {
      const cRgb = hexToRgb(appearance.custom_bg);
      bg = appearance.custom_bg;
      sidebar = mixRgb(cRgb, [255, 255, 255], 0.03);
      card = mixRgb(cRgb, [255, 255, 255], 0.055);
      subtle = mixRgb(cRgb, [255, 255, 255], 0.09);
    } else {
      bg = '#0f1115';
      sidebar = '#14161b';
      card = '#181b21';
      subtle = '#22262f';
    }
    hover = 'rgba(255, 255, 255, 0.06)';
  }

  // Core surface & ink tokens
  root.style.setProperty('--dl-bg', bg);
  root.style.setProperty('--dl-sidebar', sidebar);
  root.style.setProperty('--dl-card', card);
  root.style.setProperty('--dl-subtle', subtle);
  root.style.setProperty('--dl-hover', hover);
  root.style.setProperty('--dl-border', isDark ? 'rgba(255, 255, 255, 0.11)' : 'rgba(0, 0, 0, 0.08)');
  root.style.setProperty('--dl-border-strong', isDark ? 'rgba(255, 255, 255, 0.19)' : 'rgba(0, 0, 0, 0.15)');
  root.style.setProperty('--dl-text', isDark ? '#f4f4f5' : '#18181b');
  root.style.setProperty('--dl-text-secondary', isDark ? '#d4d4d8' : '#52525b');
  root.style.setProperty('--dl-text-muted', isDark ? '#9ca3af' : '#71717a');
  root.style.setProperty('--dl-accent', rawAccent);
  root.style.setProperty('--dl-accent-fg', accentFg);
  root.style.setProperty('--dl-accent-soft', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.22 : 0.07})`);
  root.style.setProperty('--dl-accent-border', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.42 : 0.2})`);
  root.style.setProperty('--dl-focus-ring', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.38 : 0.24})`);

  // Semantic status tokens
  if (isDark) {
    root.style.setProperty('--dl-status-ok', '#6ee7b7');
    root.style.setProperty('--dl-status-ok-bg', 'rgba(16, 185, 129, 0.12)');
    root.style.setProperty('--dl-status-ok-border', 'rgba(16, 185, 129, 0.3)');
    root.style.setProperty('--dl-status-warn', '#fcd34d');
    root.style.setProperty('--dl-status-warn-bg', 'rgba(245, 158, 11, 0.12)');
    root.style.setProperty('--dl-status-warn-border', 'rgba(245, 158, 11, 0.3)');
    root.style.setProperty('--dl-status-err', '#fda4af');
    root.style.setProperty('--dl-status-err-bg', 'rgba(244, 63, 94, 0.12)');
    root.style.setProperty('--dl-status-err-border', 'rgba(244, 63, 94, 0.3)');
    root.style.setProperty('--dl-status-info', '#7dd3fc');
    root.style.setProperty('--dl-status-info-bg', 'rgba(14, 165, 233, 0.12)');
    root.style.setProperty('--dl-status-info-border', 'rgba(14, 165, 233, 0.3)');
  } else {
    root.style.setProperty('--dl-status-ok', '#047857');
    root.style.setProperty('--dl-status-ok-bg', '#ecfdf5');
    root.style.setProperty('--dl-status-ok-border', '#a7f3d0');
    root.style.setProperty('--dl-status-warn', '#b45309');
    root.style.setProperty('--dl-status-warn-bg', '#fffbeb');
    root.style.setProperty('--dl-status-warn-border', '#fde68a');
    root.style.setProperty('--dl-status-err', '#be123c');
    root.style.setProperty('--dl-status-err-bg', '#fff1f2');
    root.style.setProperty('--dl-status-err-border', '#fecdd3');
    root.style.setProperty('--dl-status-info', '#0369a1');
    root.style.setProperty('--dl-status-info-bg', '#f0f9ff');
    root.style.setProperty('--dl-status-info-border', '#bae6fd');
  }

  root.style.setProperty(
    '--dl-composer-shadow',
    isDark
      ? '0 4px 16px -4px rgba(0, 0, 0, 0.45), 0 1px 3px rgba(0, 0, 0, 0.3)'
      : '0 2px 10px -2px rgba(0, 0, 0, 0.06), 0 1px 2px rgba(0, 0, 0, 0.04)',
  );
  root.style.setProperty(
    '--dl-popover-shadow',
    isDark
      ? '0 12px 32px -6px rgba(0, 0, 0, 0.55), 0 2px 10px -2px rgba(0, 0, 0, 0.35)'
      : '0 10px 28px -6px rgba(15, 23, 42, 0.12), 0 2px 8px -2px rgba(15, 23, 42, 0.06)',
  );

  // Harmonize Tailwind v4 slate & sky palette tokens for remaining utility classes
  const uiAccent =
    !isDark && rawLum < 0.08
      ? '#27272a'
      : isDark && rawLum > 0.85
        ? '#3b82f6'
        : rawAccent;
  const uiRgb = hexToRgb(uiAccent);

  if (!isDark) {
    root.style.setProperty('--color-slate-950', card);
    root.style.setProperty('--color-slate-900', subtle);
    root.style.setProperty('--color-slate-800', mixRgb(hexToRgb(bg), [0, 0, 0], 0.09));
    root.style.setProperty('--color-slate-700', mixRgb(hexToRgb(bg), [0, 0, 0], 0.15));
    root.style.setProperty('--color-slate-600', '#52525b');
    root.style.setProperty('--color-slate-500', '#71717a');
    root.style.setProperty('--color-slate-400', '#52525b');
    root.style.setProperty('--color-slate-300', '#3f3f46');
    root.style.setProperty('--color-slate-200', '#27272a');
    root.style.setProperty('--color-slate-100', '#18181b');
    root.style.setProperty('--color-sky-500', uiAccent);
    root.style.setProperty('--color-sky-400', mixRgb(uiRgb, [0, 0, 0], 0.1));
    root.style.setProperty('--color-sky-300', mixRgb(uiRgb, [0, 0, 0], 0.18));
    root.style.setProperty('--color-sky-200', mixRgb(uiRgb, [0, 0, 0], 0.25));
    root.style.setProperty('--color-sky-950', mixRgb(uiRgb, [255, 255, 255], 0.9));
  } else {
    root.style.setProperty('--color-slate-950', bg);
    root.style.setProperty('--color-slate-900', card);
    root.style.setProperty('--color-slate-800', '#272a33');
    root.style.setProperty('--color-slate-700', '#363a46');
    root.style.setProperty('--color-slate-600', '#525866');
    root.style.setProperty('--color-slate-500', '#71717a');
    root.style.setProperty('--color-slate-400', '#a1a1aa');
    root.style.setProperty('--color-slate-300', '#d4d4d8');
    root.style.setProperty('--color-slate-200', '#e4e4e7');
    root.style.setProperty('--color-slate-100', '#f4f4f5');
    root.style.setProperty('--color-sky-500', uiAccent);
    root.style.setProperty('--color-sky-400', mixRgb(uiRgb, [255, 255, 255], 0.18));
    root.style.setProperty('--color-sky-300', mixRgb(uiRgb, [255, 255, 255], 0.32));
    root.style.setProperty('--color-sky-200', mixRgb(uiRgb, [255, 255, 255], 0.45));
    root.style.setProperty('--color-sky-950', mixRgb(uiRgb, [0, 0, 0], 0.72));
  }

  void root.offsetHeight;
  if (typeof requestAnimationFrame !== 'undefined') {
    requestAnimationFrame(() => root.classList.remove('dl-switching'));
  } else {
    root.classList.remove('dl-switching');
  }

  return isDark;
}
