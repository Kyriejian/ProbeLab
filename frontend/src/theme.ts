import type { AppearanceSettings, PaperSurfaceKind, PaperThemePresetId } from './types';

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

export const THREE_THEME_OPTIONS: Array<{
  id: PaperThemePresetId;
  label: string;
  desc: string;
  swatches: [string, string, string];
}> = [
  {
    id: 'warm',
    label: '暖纸书房',
    desc: '低蓝光温润米纸底色',
    swatches: ['#FAF8F2', '#F4F0E6', '#1F1E1B'],
  },
  {
    id: 'pure',
    label: '纯白科研',
    desc: '中性极简纯白画布',
    swatches: ['#FFFFFF', '#F4F4F6', '#1C1C21'],
  },
  {
    id: 'obsidian',
    label: '深曜夜间',
    desc: '低眩光曜黑夜间模式',
    swatches: ['#1A1A1E', '#16161A', '#EDEDF1'],
  },
];

export const THEME_PRESETS: ThemePreset[] = [
  {
    id: 'warm',
    name: '暖纸书房',
    desc: '温润低蓝光米纸画布配曜黑墨色，适合长时间文献精读与推演',
    recommendedMode: 'light',
    accent: '#1F1E1B',
    surfaceTint: 'warm',
    customBg: '#FAF8F2',
    swatches: ['#FAF8F2', '#F4F0E6', '#1F1E1B'],
  },
  {
    id: 'percho',
    name: '纯白科研',
    desc: '微灰侧栏配纯白阅读画布，细线分隔低噪音默认风格',
    recommendedMode: 'light',
    accent: '#18181b',
    surfaceTint: 'pure',
    customBg: '#ffffff',
    swatches: ['#ffffff', '#f4f4f6', '#18181b'],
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
    name: '中性暗灰',
    desc: '中性炭灰背景配柔白文字，无蓝偏色夜间工作台',
    recommendedMode: 'dark',
    accent: '#c6c8ce',
    surfaceTint: 'pure',
    customBg: '#1a1a1e',
    swatches: ['#1a1a1e', '#232327', '#c6c8ce'],
  },
  {
    id: 'soft-dark',
    name: '柔和夜读',
    desc: '抬升一阶的中灰暗色，缓解汉字在纯黑底上的光晕',
    recommendedMode: 'dark',
    accent: '#c6c8ce',
    surfaceTint: 'custom',
    customBg: '#222226',
    swatches: ['#222226', '#2a2a2f', '#e2e2e7'],
  },
];

export const ACCENT_SWATCHES = [
  { label: '墨黑', color: '#18181b' },
  { label: '石墨灰', color: '#45474e' },
  { label: '石板蓝', color: '#1d4ed8' },
  { label: '深海蓝', color: '#0369a1' },
  { label: '深靛蓝', color: '#3730a3' },
  { label: '深林绿', color: '#047857' },
  { label: '青碧色', color: '#0f766e' },
  { label: '赭石棕', color: '#9a3412' },
];

export const DEFAULT_APPEARANCE: AppearanceSettings = {
  preset: 'warm',
  accent_color: '#1F1E1B',
  surface_tint: 'warm',
  custom_bg: '#FAF8F2',
  font_scale: 'normal',
  splash_enabled: false,
  brand_name: 'ProbeLab',
  hero_slogan: '严谨、可复现的科研工作台',
};

export const APPEARANCE_STORAGE_KEY = 'probelab-appearance-v2';
export const LEGACY_APPEARANCE_STORAGE_KEY = 'deeplab-appearance-v2';
export const THEME_MODE_STORAGE_KEY = 'probelab-theme-mode-v2';
export const LEGACY_THEME_MODE_STORAGE_KEY = 'deeplab-theme-mode-v2';
export const PAPER_SURFACE_STORAGE_KEY = 'probelab-paper-surface-v1';

export function loadPreferredPaperSurface(): PaperSurfaceKind {
  try {
    const raw = localStorage.getItem(PAPER_SURFACE_STORAGE_KEY);
    if (raw === 'pure' || raw === 'warm') return raw;
  } catch {
    // ignore storage access errors
  }
  return 'warm';
}

export function savePreferredPaperSurface(surface: PaperSurfaceKind): void {
  try {
    localStorage.setItem(PAPER_SURFACE_STORAGE_KEY, surface);
  } catch {
    // ignore storage access errors
  }
}

export function getActivePaperThemeId(
  mode: ThemeMode,
  appearance: AppearanceSettings,
): PaperThemePresetId {
  if (resolveIsDark(mode)) return 'obsidian';
  return appearance.surface_tint === 'warm' ? 'warm' : 'pure';
}

export function buildThreeThemeChange(
  preset: PaperThemePresetId,
  current: AppearanceSettings,
): { mode: ThemeMode; appearance: AppearanceSettings } {
  if (preset === 'obsidian') {
    const rememberedSurface: PaperSurfaceKind =
      current.surface_tint === 'warm' ? 'warm' : current.surface_tint === 'pure' ? 'pure' : loadPreferredPaperSurface();
    savePreferredPaperSurface(rememberedSurface);
    return {
      mode: 'dark',
      appearance: {
        ...current,
        preset: 'obsidian',
        surface_tint: rememberedSurface,
      },
    };
  }
  if (preset === 'warm') {
    savePreferredPaperSurface('warm');
    return {
      mode: 'light',
      appearance: {
        ...current,
        preset: 'warm',
        surface_tint: 'warm',
        custom_bg: '#FAF8F2',
        accent_color: '#1F1E1B',
      },
    };
  }
  savePreferredPaperSurface('pure');
  return {
    mode: 'light',
    appearance: {
      ...current,
      preset: 'percho',
      surface_tint: 'pure',
      custom_bg: '#FFFFFF',
      accent_color: '#18181B',
    },
  };
}

export function hasStoredAppearance(): boolean {
  try {
    return Boolean(
      localStorage.getItem(APPEARANCE_STORAGE_KEY) ||
        localStorage.getItem(LEGACY_APPEARANCE_STORAGE_KEY),
    );
  } catch {
    return false;
  }
}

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
      if (!localStorage.getItem(APPEARANCE_STORAGE_KEY) && appearance.brand_name === 'DeepLab') {
        appearance.brand_name = 'ProbeLab';
      }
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
    if (appearance.surface_tint === 'warm' || appearance.surface_tint === 'pure') {
      localStorage.setItem(PAPER_SURFACE_STORAGE_KEY, appearance.surface_tint);
    }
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
  const paperSurface: PaperSurfaceKind = appearance.surface_tint === 'warm' ? 'warm' : 'pure';
  root.classList.add('dl-switching');
  root.classList.toggle('dark', isDark);
  root.classList.toggle('light', !isDark);
  root.setAttribute('data-paper-surface', paperSurface);
  root.style.colorScheme = isDark ? 'dark' : 'light';

  // Crisp desktop typography scale
  const basePx =
    appearance.font_scale === 'compact'
      ? '13.5px'
      : appearance.font_scale === 'comfortable'
        ? '15.5px'
        : '14.5px';
  root.style.fontSize = basePx;
  root.style.setProperty('--dl-base-font', basePx);

  // Resolve effective accent with reliable light/dark contrast
  let rawAccent = appearance.accent_color || '#18181b';
  const rawRgb = hexToRgb(rawAccent);
  const rawLum = relativeLuminance(rawRgb);
  if (isDark && rawLum < 0.08) {
    rawAccent = '#c6c8ce';
  } else if (!isDark && rawLum > 0.85) {
    rawAccent = '#18181b';
  }
  const accRgb = hexToRgb(rawAccent);
  const accLum = relativeLuminance(accRgb);
  const accentFg = accLum > 0.42 ? '#17181b' : '#ffffff';

  // Resolve neutral surface layers (outer canvas + floating rounded panes)
  let canvas = '#efeff3';
  let bg = '#ffffff';
  let sidebar = '#f4f4f6';
  let sidebarCard = '#ffffff';
  let card = '#ffffff';
  let popover = '#ffffff';
  let elevated = '#ffffff';
  let subtle = '#f1f1f4';
  let sel = '#ececef';
  let hover = 'rgba(28, 28, 33, 0.045)';
  let border = '#e3e3e8';
  let borderSoft = '#ececf0';
  let borderStrong = '#d1d1d9';
  let switchOff = '#d8d8df';
  let kbdBg = '#f4f4f6';
  let text = '#1c1c21';
  let textSecondary = '#4b4b53';
  let textMuted = '#767680';
  let scrollbar = '#b9b9c2';

  if (!isDark) {
    if (appearance.surface_tint === 'warm') {
      canvas = '#EDE8DB';
      bg = '#FAF8F2';
      sidebar = '#F4F0E6';
      sidebarCard = '#F4F0E6';
      card = '#FFFFFF';
      popover = '#FAF8F2';
      elevated = '#FFFEFA';
      subtle = '#EFECE2';
      sel = '#E8E3D6';
      hover = 'rgba(31, 30, 27, 0.048)';
      border = '#E7E2D5';
      borderSoft = '#ECE8DC';
      borderStrong = '#D6CFC0';
      switchOff = '#D8D2C5';
      kbdBg = '#EFECE2';
      text = '#1F1E1B';
      textSecondary = '#4A4740';
      textMuted = '#6C6960';
      scrollbar = '#C7C0B0';
    } else if (appearance.surface_tint === 'soft') {
      canvas = '#eaedf3';
      bg = '#f8f9fb';
      sidebar = '#f0f2f6';
      sidebarCard = '#ffffff';
      card = '#ffffff';
      popover = '#ffffff';
      elevated = '#ffffff';
      subtle = '#edf0f5';
      sel = '#e4e8f0';
      border = '#dfe3ec';
      borderSoft = '#eaedf3';
      borderStrong = '#cbd1de';
      switchOff = '#d0d6e2';
      kbdBg = '#f0f2f6';
    } else if (appearance.surface_tint === 'custom' && appearance.custom_bg) {
      const cRgb = hexToRgb(appearance.custom_bg);
      canvas = mixRgb(cRgb, [0, 0, 0], 0.065);
      bg = appearance.custom_bg;
      sidebar = mixRgb(cRgb, [0, 0, 0], 0.04);
      sidebarCard = mixRgb(cRgb, [255, 255, 255], 0.72);
      card = mixRgb(cRgb, [255, 255, 255], 0.6);
      popover = '#ffffff';
      elevated = '#ffffff';
      subtle = mixRgb(cRgb, [0, 0, 0], 0.055);
      sel = mixRgb(cRgb, [0, 0, 0], 0.08);
      border = mixRgb(cRgb, [0, 0, 0], 0.11);
      borderSoft = mixRgb(cRgb, [0, 0, 0], 0.075);
      borderStrong = mixRgb(cRgb, [0, 0, 0], 0.18);
      switchOff = mixRgb(cRgb, [0, 0, 0], 0.15);
      kbdBg = mixRgb(cRgb, [0, 0, 0], 0.045);
    }
  } else {
    canvas = '#111114';
    sidebarCard = '#1d1d22';
    text = '#ededf1';
    textSecondary = '#b9b9c1';
    textMuted = '#8b8b94';
    hover = 'rgba(237, 237, 241, 0.06)';
    scrollbar = '#56565f';
    if (appearance.surface_tint === 'warm') {
      canvas = '#100f0d';
      bg = '#1a1917';
      sidebar = '#151412';
      sidebarCard = '#1c1b18';
      card = '#23211e';
      popover = '#272521';
      elevated = '#2a2824';
      subtle = '#2c2925';
      sel = '#33302b';
      border = '#35322d';
      borderSoft = '#2e2b26';
      borderStrong = '#46423b';
      switchOff = '#413d36';
      kbdBg = '#2c2925';
    } else if (
      appearance.surface_tint === 'custom' &&
      appearance.custom_bg &&
      relativeLuminance(hexToRgb(appearance.custom_bg)) < 0.2
    ) {
      const cRgb = hexToRgb(appearance.custom_bg);
      const isSoftDark =
        appearance.preset === 'soft-dark' || appearance.custom_bg.trim().toLowerCase() === '#222226';
      canvas = isSoftDark ? '#18181c' : mixRgb(cRgb, [0, 0, 0], 0.28);
      bg = appearance.custom_bg;
      sidebar = mixRgb(cRgb, [0, 0, 0], 0.12);
      sidebarCard = isSoftDark ? '#24242a' : mixRgb(cRgb, [255, 255, 255], 0.03);
      card = mixRgb(cRgb, [255, 255, 255], 0.045);
      popover = mixRgb(cRgb, [255, 255, 255], 0.065);
      elevated = mixRgb(cRgb, [255, 255, 255], 0.08);
      subtle = mixRgb(cRgb, [255, 255, 255], 0.085);
      sel = mixRgb(cRgb, [255, 255, 255], 0.11);
      border = mixRgb(cRgb, [255, 255, 255], 0.12);
      borderSoft = mixRgb(cRgb, [255, 255, 255], 0.075);
      borderStrong = mixRgb(cRgb, [255, 255, 255], 0.2);
      switchOff = mixRgb(cRgb, [255, 255, 255], 0.16);
      kbdBg = mixRgb(cRgb, [255, 255, 255], 0.07);
      text = '#e2e2e7';
      textMuted = '#96969f';
      scrollbar = '#5c5c66';
    } else {
      canvas = '#111114';
      bg = '#1a1a1e';
      sidebar = '#16161a';
      sidebarCard = '#1d1d22';
      card = '#232327';
      popover = '#26262b';
      elevated = '#28282e';
      subtle = '#2d2d33';
      sel = '#2f3035';
      border = '#333339';
      borderSoft = '#2c2c32';
      borderStrong = '#42424a';
      switchOff = '#3f3f47';
      kbdBg = '#2b2b32';
    }
  }

  root.style.setProperty('--dl-canvas', canvas);
  root.style.setProperty('--dl-bg', bg);
  root.style.setProperty('--dl-sidebar', sidebar);
  root.style.setProperty('--dl-sidebar-card', sidebarCard);
  root.style.setProperty('--dl-card', card);
  root.style.setProperty('--dl-popover', popover);
  root.style.setProperty('--dl-elevated', elevated);
  root.style.setProperty('--dl-subtle', subtle);
  root.style.setProperty('--dl-surface-2', subtle);
  root.style.setProperty('--dl-sel', sel);
  root.style.setProperty('--dl-hover', hover);
  root.style.setProperty('--dl-wash-bg', isDark ? 'rgba(237, 237, 241, 0.04)' : 'rgba(28, 28, 33, 0.03)');
  root.style.setProperty('--dl-border', border);
  root.style.setProperty('--dl-border-soft', borderSoft);
  root.style.setProperty('--dl-border-strong', borderStrong);
  root.style.setProperty('--dl-switch-off', switchOff);
  root.style.setProperty('--dl-kbd-bg', kbdBg);
  root.style.setProperty('--dl-text', text);
  root.style.setProperty('--dl-text-secondary', textSecondary);
  root.style.setProperty('--dl-text-muted', textMuted);
  root.style.setProperty('--dl-muted', textMuted);
  root.style.setProperty('--dl-scrollbar', scrollbar);
  root.style.setProperty('--dl-code-bg', isDark ? 'rgba(237, 237, 241, 0.05)' : 'rgba(28, 28, 33, 0.035)');
  root.style.setProperty('--dl-code-inline-bg', isDark ? 'rgba(237, 237, 241, 0.085)' : 'rgba(28, 28, 33, 0.06)');
  root.style.setProperty('--dl-accent', rawAccent);
  root.style.setProperty('--dl-accent-fg', accentFg);
  root.style.setProperty('--dl-accent-soft', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.18 : 0.065})`);
  root.style.setProperty('--dl-accent-border', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.36 : 0.18})`);
  root.style.setProperty('--dl-focus-ring', `rgba(${accRgb[0]}, ${accRgb[1]}, ${accRgb[2]}, ${isDark ? 0.28 : 0.2})`);

  if (isDark) {
    root.style.setProperty('--dl-status-ok', '#6ee7b7');
    root.style.setProperty('--dl-status-ok-bg', 'rgba(16, 185, 129, 0.12)');
    root.style.setProperty('--dl-status-ok-border', 'rgba(16, 185, 129, 0.28)');
    root.style.setProperty('--dl-status-warn', '#fcd34d');
    root.style.setProperty('--dl-status-warn-bg', 'rgba(245, 158, 11, 0.12)');
    root.style.setProperty('--dl-status-warn-border', 'rgba(245, 158, 11, 0.28)');
    root.style.setProperty('--dl-status-err', '#f28b82');
    root.style.setProperty('--dl-status-err-bg', 'rgba(242, 139, 130, 0.12)');
    root.style.setProperty('--dl-status-err-border', 'rgba(242, 139, 130, 0.28)');
    root.style.setProperty('--dl-status-info', '#7dd3fc');
    root.style.setProperty('--dl-status-info-bg', 'rgba(14, 165, 233, 0.12)');
    root.style.setProperty('--dl-status-info-border', 'rgba(14, 165, 233, 0.28)');
  } else {
    root.style.setProperty('--dl-status-ok', '#047857');
    root.style.setProperty('--dl-status-ok-bg', '#ecfdf5');
    root.style.setProperty('--dl-status-ok-border', '#a7f3d0');
    root.style.setProperty('--dl-status-warn', '#b45309');
    root.style.setProperty('--dl-status-warn-bg', '#fffbeb');
    root.style.setProperty('--dl-status-warn-border', '#fde68a');
    root.style.setProperty('--dl-status-err', '#c93b3b');
    root.style.setProperty('--dl-status-err-bg', '#fef2f2');
    root.style.setProperty('--dl-status-err-border', '#fecaca');
    root.style.setProperty('--dl-status-info', '#0369a1');
    root.style.setProperty('--dl-status-info-bg', '#f0f9ff');
    root.style.setProperty('--dl-status-info-border', '#bae6fd');
  }

  const popoverShadow = isDark
    ? '0 12px 28px -8px rgba(0, 0, 0, 0.52), 0 1px 4px rgba(0, 0, 0, 0.35)'
    : '0 8px 24px -6px rgba(20, 22, 30, 0.14), 0 1px 3px rgba(20, 22, 30, 0.06)';
  root.style.setProperty('--dl-composer-shadow', 'none');
  root.style.setProperty('--dl-popover-shadow', popoverShadow);
  root.style.setProperty('--dl-elevated-shadow', popoverShadow);

  // Harmonize Tailwind v4 slate & sky palette tokens for remaining utility classes
  const uiAccent =
    !isDark && rawLum < 0.08
      ? '#45474e'
      : isDark && rawLum > 0.85
        ? '#c6c8ce'
        : rawAccent;
  const uiRgb = hexToRgb(uiAccent);

  if (!isDark) {
    root.style.setProperty('--color-slate-950', card);
    root.style.setProperty('--color-slate-900', subtle);
    root.style.setProperty('--color-slate-800', border);
    root.style.setProperty('--color-slate-700', borderStrong);
    root.style.setProperty('--color-slate-600', '#52525b');
    root.style.setProperty('--color-slate-500', '#767680');
    root.style.setProperty('--color-slate-400', '#4b4b53');
    root.style.setProperty('--color-slate-300', '#3f3f46');
    root.style.setProperty('--color-slate-200', '#27272a');
    root.style.setProperty('--color-slate-100', '#1c1c21');
    root.style.setProperty('--color-sky-500', uiAccent);
    root.style.setProperty('--color-sky-400', mixRgb(uiRgb, [0, 0, 0], 0.1));
    root.style.setProperty('--color-sky-300', mixRgb(uiRgb, [0, 0, 0], 0.18));
    root.style.setProperty('--color-sky-200', mixRgb(uiRgb, [0, 0, 0], 0.25));
    root.style.setProperty('--color-sky-950', mixRgb(uiRgb, [255, 255, 255], 0.9));
  } else {
    root.style.setProperty('--color-slate-950', bg);
    root.style.setProperty('--color-slate-900', card);
    root.style.setProperty('--color-slate-800', border);
    root.style.setProperty('--color-slate-700', borderStrong);
    root.style.setProperty('--color-slate-600', '#56565f');
    root.style.setProperty('--color-slate-500', '#8b8b94');
    root.style.setProperty('--color-slate-400', '#a1a1aa');
    root.style.setProperty('--color-slate-300', '#d4d4d8');
    root.style.setProperty('--color-slate-200', '#e4e4e7');
    root.style.setProperty('--color-slate-100', text);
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
