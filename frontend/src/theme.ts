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
    name: '极简纯白',
    desc: '留白纯粹、墨黑点缀，极简桌面原生质感',
    recommendedMode: 'light',
    accent: '#18181b',
    surfaceTint: 'pure',
    customBg: '#ffffff',
    swatches: ['#ffffff', '#f4f4f5', '#18181b'],
  },
  {
    id: 'warm',
    name: '温润宣纸',
    desc: '柔和暖白护眼底色，适合长时间文献精读',
    recommendedMode: 'light',
    accent: '#9a3412',
    surfaceTint: 'warm',
    customBg: '#fbfaf6',
    swatches: ['#fbfaf6', '#f2efe7', '#9a3412'],
  },
  {
    id: 'indigo',
    name: '学术靛蓝',
    desc: '现代清爽冷白搭配理性靛蓝强调色',
    recommendedMode: 'light',
    accent: '#4f46e5',
    surfaceTint: 'soft',
    customBg: '#f9fafb',
    swatches: ['#f9fafb', '#eef2ff', '#4f46e5'],
  },
  {
    id: 'emerald',
    name: '生命科学',
    desc: '自然清透森林绿，契合生物与医药科研',
    recommendedMode: 'light',
    accent: '#059669',
    surfaceTint: 'pure',
    customBg: '#ffffff',
    swatches: ['#ffffff', '#ecfdf5', '#059669'],
  },
  {
    id: 'ocean',
    name: '深海青蓝',
    desc: '通透科技蓝青色调，层次清晰锐利',
    recommendedMode: 'light',
    accent: '#0284c7',
    surfaceTint: 'soft',
    customBg: '#f8fafc',
    swatches: ['#f8fafc', '#e0f2fe', '#0284c7'],
  },
  {
    id: 'obsidian',
    name: '静谧暗夜',
    desc: '中性碳黑深色工作台，夜间代码与实验专注',
    recommendedMode: 'dark',
    accent: '#3b82f6',
    surfaceTint: 'pure',
    customBg: '#0e0f12',
    swatches: ['#0e0f12', '#1a1c23', '#3b82f6'],
  },
];

export const ACCENT_SWATCHES = [
  { label: '曜石墨', color: '#18181b' },
  { label: '理性蓝', color: '#2563eb' },
  { label: '学术靛', color: '#4f46e5' },
  { label: '深海青', color: '#0284c7' },
  { label: '生科绿', color: '#059669' },
  { label: '青碧色', color: '#0d9488' },
  { label: '紫晶色', color: '#7c3aed' },
  { label: '赭石棕', color: '#9a3412' },
  { label: '朱砂红', color: '#e11d48' },
];

export const DEFAULT_APPEARANCE: AppearanceSettings = {
  preset: 'percho',
  accent_color: '#18181b',
  surface_tint: 'pure',
  custom_bg: '#ffffff',
  font_scale: 'normal',
  splash_enabled: true,
  brand_name: 'ProbeLab',
  hero_slogan: '做你所想，严谨致知',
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
      ? '14.5px'
      : appearance.font_scale === 'comfortable'
        ? '16.5px'
        : '15.5px';
  root.style.fontSize = basePx;
  root.style.setProperty('--dl-base-font', basePx);

  // Resolve effective accent (in dark mode, if accent is very dark ink like #18181b, lift it to crisp light ink for visibility)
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
  let sidebar = '#ffffff';
  let card = '#ffffff';
  let subtle = '#f6f6f7';
  let hover = 'rgba(0, 0, 0, 0.04)';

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
    } else {
      bg = '#ffffff';
      sidebar = '#fcfcfc';
      card = '#ffffff';
      subtle = '#f4f4f5';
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
      bg = '#0e0f12';
      sidebar = '#131418';
      card = '#17191e';
      subtle = '#20232a';
    }
    hover = 'rgba(255, 255, 255, 0.055)';
  }

  // Set semantic DeepLab CSS variables
  root.style.setProperty('--dl-bg', bg);
  root.style.setProperty('--dl-sidebar', sidebar);
  root.style.setProperty('--dl-card', card);
  root.style.setProperty('--dl-subtle', isDark && subtle === '#20232a' ? '#232630' : subtle);
  root.style.setProperty('--dl-hover', hover);
  root.style.setProperty('--dl-border', isDark ? 'rgba(255, 255, 255, 0.11)' : 'rgba(0, 0, 0, 0.075)');
  root.style.setProperty('--dl-border-strong', isDark ? 'rgba(255, 255, 255, 0.20)' : 'rgba(0, 0, 0, 0.14)');
  root.style.setProperty('--dl-text', isDark ? '#f4f4f5' : '#18181b');
  root.style.setProperty('--dl-text-secondary', isDark ? '#d4d4d8' : '#52525b');
  root.style.setProperty('--dl-text-muted', isDark ? '#9ca3af' : '#9ca3af');
  root.style.setProperty('--dl-accent', rawAccent);
  root.style.setProperty('--dl-accent-fg', accentFg);
  root.style.setProperty('--dl-accent-soft', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.24 : 0.08})`);
  root.style.setProperty('--dl-accent-border', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.45 : 0.22})`);
  root.style.setProperty(
    '--dl-composer-shadow',
    isDark
      ? '0 10px 36px -8px rgba(0, 0, 0, 0.55), 0 2px 10px -2px rgba(0, 0, 0, 0.35)'
      : '0 6px 28px -6px rgba(0, 0, 0, 0.06), 0 2px 8px -2px rgba(0, 0, 0, 0.03)',
  );
  root.style.setProperty(
    '--dl-popover-shadow',
    isDark
      ? '0 18px 48px -8px rgba(0, 0, 0, 0.65), 0 4px 16px -2px rgba(0, 0, 0, 0.4)'
      : '0 16px 42px -8px rgba(15, 23, 42, 0.12), 0 4px 14px -4px rgba(15, 23, 42, 0.06)',
  );

  // Also harmonize Tailwind v4 slate & sky palette tokens so every sub-component adapts cleanly!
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
    root.style.setProperty('--color-slate-600', '#71717a');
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

  // Force immediate style commit with transitions disabled, then re-enable transitions
  void root.offsetHeight;
  if (typeof requestAnimationFrame !== 'undefined') {
    requestAnimationFrame(() => root.classList.remove('dl-switching'));
  } else {
    root.classList.remove('dl-switching');
  }

  return isDark;
}
