import React, { useEffect, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Cpu,
  FolderOpen,
  Image as ImageIcon,
  Loader2,
  Monitor,
  Moon,
  Palette,
  Play,
  Plug,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Sun,
  X,
} from 'lucide-react';
import { api } from '../api';
import {
  ACCENT_SWATCHES,
  DEFAULT_APPEARANCE,
  THEME_PRESETS,
  type ThemeMode,
} from '../theme';
import type { AppearanceSettings, HardwareInfo, PublicConfig } from '../types';

declare global {
  interface Window {
    deeplabDesktop?: {
      pickDirectory: () => Promise<string | null>;
      revealPath: (p: string) => void;
    };
  }
}

type SettingsTab = 'appearance' | 'chat' | 'image' | 'workspace';

interface Props {
  open: boolean;
  initialTab?: SettingsTab;
  onClose: () => void;
  config: PublicConfig | null;
  themeMode: ThemeMode;
  appearance: AppearanceSettings;
  hardware?: HardwareInfo | null;
  onAppearanceChange: (mode: ThemeMode, appearance: AppearanceSettings) => void;
  onReplaySplash: () => void;
  onSaved: (cfg: PublicConfig) => void;
}

const inputCls =
  'w-full rounded-xl border px-3.5 py-2.5 text-[14px] outline-none transition bg-[var(--dl-subtle)] border-[var(--dl-border-strong)] text-[var(--dl-text)] focus:border-[var(--dl-accent)]';

export const SettingsModal: React.FC<Props> = ({
  open,
  initialTab = 'appearance',
  onClose,
  config,
  themeMode,
  appearance,
  hardware,
  onAppearanceChange,
  onReplaySplash,
  onSaved,
}) => {
  const [tab, setTab] = useState<SettingsTab>(initialTab);
  const [providerType, setProviderType] = useState<'openai' | 'anthropic'>('openai');
  const [baseUrl, setBaseUrl] = useState('https://api.openai.com/v1');
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('gpt-4o');
  const [contextWindow, setContextWindow] = useState(256000);
  const [maxTurns, setMaxTurns] = useState(40);

  const [imgReuse, setImgReuse] = useState(true);
  const [imgBaseUrl, setImgBaseUrl] = useState('https://api.openai.com/v1');
  const [imgApiKey, setImgApiKey] = useState('');
  const [imgModel, setImgModel] = useState('gpt-image-1');
  const [imgSize, setImgSize] = useState('1024x1024');
  const [workspaceDir, setWorkspaceDir] = useState('');

  const [models, setModels] = useState<{ id: string; is_image_candidate: boolean }[]>([]);
  const [imageModels, setImageModels] = useState<{ id: string; is_image_candidate: boolean }[]>([]);
  const [modelSearch, setModelSearch] = useState('');
  const [loadingModels, setLoadingModels] = useState(false);
  const [loadingImgModels, setLoadingImgModels] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setFeedback(null);
    }
  }, [open, initialTab]);

  useEffect(() => {
    if (!config) return;
    setProviderType(config.chat.provider_type);
    setBaseUrl(config.chat.base_url);
    setApiKey('');
    setModel(config.chat.model);
    setContextWindow(config.chat.context_window);
    setMaxTurns(config.chat.max_turns);
    setImgReuse(config.image.use_chat_credentials);
    setImgBaseUrl(config.image.base_url);
    setImgApiKey('');
    setImgModel(config.image.model);
    setImgSize(config.image.default_size);
    setWorkspaceDir(config.default_workspace);
  }, [config, open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const updateAppearance = (patch: Partial<AppearanceSettings>, nextMode?: ThemeMode) => {
    onAppearanceChange(nextMode ?? themeMode, { ...appearance, ...patch });
  };

  const applyPreset = (presetId: string) => {
    const preset = THEME_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    onAppearanceChange(preset.recommendedMode, {
      ...appearance,
      preset: preset.id,
      accent_color: preset.accent,
      surface_tint: preset.surfaceTint,
      custom_bg: preset.customBg,
    });
  };

  const handleFetchModels = async () => {
    setLoadingModels(true);
    setFeedback(null);
    try {
      const res = await api.listModels({
        target: 'chat',
        base_url: baseUrl,
        api_key: apiKey || undefined,
        provider_type: providerType,
      });
      setModels(res.models);
      setFeedback({ ok: true, text: `成功获取 ${res.count} 个可用对话模型。` });
    } catch (e: any) {
      setFeedback({ ok: false, text: e.message || '获取模型列表失败' });
    } finally {
      setLoadingModels(false);
    }
  };

  const handleFetchImageModels = async () => {
    setLoadingImgModels(true);
    setFeedback(null);
    try {
      const res = await api.listModels({
        target: 'image',
        base_url: imgReuse ? baseUrl : imgBaseUrl,
        api_key: imgReuse ? apiKey || undefined : imgApiKey || undefined,
        provider_type: imgReuse ? providerType : 'openai',
      });
      setImageModels(res.models);
      setFeedback({ ok: true, text: `成功获取 ${res.count} 个生图接口可用模型。` });
    } catch (e: any) {
      setFeedback({ ok: false, text: e.message || '获取生图模型列表失败' });
    } finally {
      setLoadingImgModels(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setFeedback(null);
    try {
      const res = await api.updateConfig({
        chat: {
          provider_type: providerType,
          base_url: baseUrl,
          ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
          model: model.trim(),
          context_window: contextWindow,
          max_turns: maxTurns,
        },
        image: {
          use_chat_credentials: imgReuse,
          base_url: imgBaseUrl,
          ...(imgApiKey.trim() ? { api_key: imgApiKey.trim() } : {}),
          model: imgModel.trim(),
          default_size: imgSize,
        },
        default_workspace: workspaceDir,
        theme: themeMode,
        appearance,
      });
      onSaved(res.config);
      setApiKey('');
      setImgApiKey('');
      setFeedback({ ok: true, text: '外观主题与双轨模型配置均已保存生效。' });
    } catch (e: any) {
      setFeedback({ ok: false, text: e.message || '保存失败' });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    await handleSave();
    setTesting(true);
    try {
      const res = await api.testModel();
      setFeedback({ ok: true, text: `连接成功 (${res.model})：${res.reply}` });
    } catch (e: any) {
      setFeedback({ ok: false, text: `连接测试失败：${e.message}` });
    } finally {
      setTesting(false);
    }
  };

  const filteredModels = models.filter((m) => m.id.toLowerCase().includes(modelSearch.toLowerCase()));
  const imageCandidates = (imageModels.length ? imageModels : models).filter((m) =>
    imageModels.length ? true : m.is_image_candidate,
  );

  const navItems: { id: SettingsTab; label: string; icon: React.ReactNode }[] = [
    { id: 'appearance', label: '外观与配色', icon: <Palette className="h-4 w-4" /> },
    { id: 'chat', label: '对话大模型', icon: <Plug className="h-4 w-4" /> },
    { id: 'image', label: '科研生图模型', icon: <ImageIcon className="h-4 w-4" /> },
    { id: 'workspace', label: '工作区与环境', icon: <Cpu className="h-4 w-4" /> },
  ];

  return (
    <div
      className="fixed inset-0 z-50 bg-black/35 backdrop-blur-[3px] flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="ProbeLab 设置"
        onClick={(e) => e.stopPropagation()}
        className="dl-popover dl-pop-in w-full max-w-3xl h-[82vh] max-h-[720px] rounded-3xl overflow-hidden flex flex-col"
      >
        {/* Top Header */}
        <div
          className="flex items-center justify-between px-6 py-4 border-b shrink-0"
          style={{ borderColor: 'var(--dl-border)' }}
        >
          <div className="text-[17px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
            设置
          </div>
          <button
            type="button"
            aria-label="关闭设置"
            onClick={onClose}
            className="h-8 w-8 rounded-full flex items-center justify-center hover:bg-[var(--dl-hover)] transition"
            style={{ color: 'var(--dl-text-secondary)' }}
          >
            <X className="h-[18px] w-[18px]" />
          </button>
        </div>

        {/* 2-Column Body */}
        <div className="flex-1 min-h-0 flex flex-col sm:flex-row">
          {/* Left Tab Rail */}
          <aside
            className="sm:w-48 shrink-0 p-3 flex sm:flex-col gap-1 overflow-x-auto sm:overflow-visible border-b sm:border-b-0 sm:border-r"
            style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-sidebar)' }}
          >
            {navItems.map((item) => {
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className="flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[14px] whitespace-nowrap text-left hover:bg-[var(--dl-hover)]"
                  style={{
                    backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                    fontWeight: active ? 500 : 400,
                  }}
                >
                  <span style={{ color: active ? 'var(--dl-accent)' : 'var(--dl-text-muted)' }}>{item.icon}</span>
                  <span>{item.label}</span>
                </button>
              );
            })}
          </aside>

          {/* Right Settings Content */}
          <div className="flex-1 overflow-y-auto p-6 space-y-6">
            {tab === 'appearance' && (
              <div className="space-y-6">
                {/* Light / Dark / System */}
                <section className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      明暗外观
                    </h3>
                    <button
                      type="button"
                      onClick={() => onAppearanceChange('light', { ...DEFAULT_APPEARANCE })}
                      className="inline-flex items-center gap-1 text-[13px] hover:underline"
                      style={{ color: 'var(--dl-text-muted)' }}
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> 恢复默认纯白
                    </button>
                  </div>
                  <div className="grid grid-cols-3 gap-2.5">
                    {(
                      [
                        ['light', '浅色模式', Sun],
                        ['dark', '深色模式', Moon],
                        ['system', '跟随系统', Monitor],
                      ] as const
                    ).map(([m, label, Icon]) => {
                      const active = themeMode === m;
                      return (
                        <button
                          key={m}
                          type="button"
                          onClick={() => onAppearanceChange(m, appearance)}
                          className="flex items-center justify-center gap-2 rounded-2xl py-3 px-3 border text-[14px]"
                          style={{
                            background: active ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            color: 'var(--dl-text)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          <Icon className="h-4 w-4" />
                          <span>{label}</span>
                        </button>
                      );
                    })}
                  </div>
                </section>

                {/* Curated Theme Presets */}
                <section className="space-y-2.5">
                  <h3 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    精选主题配色
                  </h3>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                    {THEME_PRESETS.map((p) => {
                      const active = appearance.preset === p.id;
                      return (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => applyPreset(p.id)}
                          className="rounded-2xl p-3.5 border text-left space-y-2.5 hover:border-[var(--dl-border-strong)]"
                          style={{
                            backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          <div className="flex items-center justify-between">
                            <div className="flex items-center gap-1.5">
                              {p.swatches.map((hex, idx) => (
                                <span
                                  key={idx}
                                  className="h-4 w-4 rounded-full border border-black/15"
                                  style={{ backgroundColor: hex }}
                                />
                              ))}
                            </div>
                            {active && <Check className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />}
                          </div>
                          <div>
                            <div className="text-[14px] font-medium" style={{ color: 'var(--dl-text)' }}>
                              {p.name}
                            </div>
                            <div className="text-[12px] mt-0.5 leading-snug" style={{ color: 'var(--dl-text-muted)' }}>
                              {p.desc}
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </section>

                {/* Custom Accent Color Picker */}
                <section className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      自定义强调色
                    </h3>
                    <span className="font-mono text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                      {appearance.accent_color.toUpperCase()}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    {ACCENT_SWATCHES.map((sw) => {
                      const active = appearance.accent_color.toLowerCase() === sw.color.toLowerCase();
                      return (
                        <button
                          key={sw.color}
                          type="button"
                          title={sw.label}
                          onClick={() => updateAppearance({ accent_color: sw.color, preset: 'custom' })}
                          className="h-8 w-8 rounded-full flex items-center justify-center transition hover:scale-105"
                          style={{
                            backgroundColor: sw.color,
                            boxShadow: active ? `0 0 0 2px var(--dl-card), 0 0 0 4px ${sw.color}` : undefined,
                          }}
                        >
                          {active && <Check className="h-4 w-4 text-white" />}
                        </button>
                      );
                    })}
                    <label
                      className="inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-[13px] cursor-pointer hover:bg-[var(--dl-hover)]"
                      style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                    >
                      <input
                        type="color"
                        value={appearance.accent_color}
                        onChange={(e) => updateAppearance({ accent_color: e.target.value, preset: 'custom' })}
                        className="h-5 w-5 rounded cursor-pointer border-0 bg-transparent p-0"
                      />
                      <span>调色盘自选</span>
                    </label>
                  </div>
                </section>

                {/* Surface Tint + Custom Background */}
                <section className="space-y-2.5">
                  <h3 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    画布背景底色
                  </h3>
                  <div className="flex flex-wrap items-center gap-2">
                    {(
                      [
                        ['pure', '纯净底色'],
                        ['soft', '柔和微灰'],
                        ['warm', '温润护眼'],
                        ['custom', '自定义底色'],
                      ] as const
                    ).map(([id, label]) => {
                      const active = appearance.surface_tint === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => updateAppearance({ surface_tint: id, preset: 'custom' })}
                          className="rounded-xl px-3.5 py-2 text-[13.5px] border"
                          style={{
                            background: active ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            color: 'var(--dl-text)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          {label}
                        </button>
                      );
                    })}
                    {appearance.surface_tint === 'custom' && (
                      <label
                        className="inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-[13px] cursor-pointer"
                        style={{ borderColor: 'var(--dl-border-strong)' }}
                      >
                        <input
                          type="color"
                          value={appearance.custom_bg || '#ffffff'}
                          onChange={(e) => updateAppearance({ custom_bg: e.target.value, surface_tint: 'custom', preset: 'custom' })}
                          className="h-5 w-5 border-0 bg-transparent p-0 cursor-pointer"
                        />
                        <span className="font-mono">{(appearance.custom_bg || '#ffffff').toUpperCase()}</span>
                      </label>
                    )}
                  </div>
                </section>

                {/* Font Scale */}
                <section className="space-y-2.5">
                  <h3 className="text-[15px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    界面文字大小
                  </h3>
                  <div className="grid grid-cols-3 gap-2">
                    {(
                      [
                        ['compact', '紧凑 (14.5px)'],
                        ['normal', '标准 (15.5px)'],
                        ['comfortable', '舒展大字 (16.5px)'],
                      ] as const
                    ).map(([scale, label]) => {
                      const active = appearance.font_scale === scale;
                      return (
                        <button
                          key={scale}
                          type="button"
                          onClick={() => updateAppearance({ font_scale: scale })}
                          className="rounded-xl py-2.5 px-3 text-[13.5px] border"
                          style={{
                            background: active ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                            borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                            color: 'var(--dl-text)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>
                </section>

                {/* Brand & Slogan + Splash Animation */}
                <section className="space-y-3 pt-2 border-t" style={{ borderColor: 'var(--dl-border)' }}>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block space-y-1.5">
                      <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        品牌标题
                      </span>
                      <input
                        value={appearance.brand_name}
                        onChange={(e) => updateAppearance({ brand_name: e.target.value })}
                        placeholder="ProbeLab"
                        className={inputCls}
                      />
                    </label>
                    <label className="block space-y-1.5">
                      <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        首页欢迎语
                      </span>
                      <input
                        value={appearance.hero_slogan}
                        onChange={(e) => updateAppearance({ hero_slogan: e.target.value })}
                        placeholder="做你所想，严谨致知"
                        className={inputCls}
                      />
                    </label>
                  </div>

                  <div
                    className="rounded-2xl p-4 border flex flex-wrap items-center justify-between gap-3"
                    style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
                  >
                    <div className="space-y-0.5">
                      <div className="text-[14px] font-medium flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                        <Sparkles className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                        启动粒子点阵过渡动画
                      </div>
                      <div className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                        打开软件时展示粒子星云环绕品牌字标的优雅入场过渡
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={onReplaySplash}
                        className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[13px] transition hover:bg-[var(--dl-hover)]"
                        style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                      >
                        <Play className="h-3.5 w-3.5" /> 预览动画
                      </button>
                      <input
                        type="checkbox"
                        checked={appearance.splash_enabled}
                        onChange={(e) => updateAppearance({ splash_enabled: e.target.checked })}
                        className="h-4 w-4 cursor-pointer"
                        style={{ accentColor: 'var(--dl-accent)' }}
                      />
                    </div>
                  </div>
                </section>
              </div>
            )}

            {tab === 'chat' && (
              <div className="space-y-4">
                <div>
                  <h3 className="text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    科研对话与推理大模型
                  </h3>
                  <p className="text-[13.5px] mt-1" style={{ color: 'var(--dl-text-muted)' }}>
                    兼容 OpenAI / Anthropic 接口，支持任意中转与本机推理服务。
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <label className="block space-y-1.5">
                    <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      接口协议
                    </span>
                    <select
                      value={providerType}
                      onChange={(e) => setProviderType(e.target.value as 'openai' | 'anthropic')}
                      className={inputCls}
                    >
                      <option value="openai">OpenAI 兼容</option>
                      <option value="anthropic">Anthropic 兼容</option>
                    </select>
                  </label>
                  <label className="sm:col-span-2 block space-y-1.5">
                    <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      API Base URL
                    </span>
                    <input
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      placeholder="https://api.openai.com/v1"
                      className={`${inputCls} font-mono`}
                    />
                  </label>
                </div>

                <label className="block space-y-1.5">
                  <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                    API Key
                    {config?.chat.has_api_key && (
                      <span className="ml-2 text-emerald-600 dark:text-emerald-400">
                        已保存（{config.chat.api_key_preview}，留空保持不变）
                      </span>
                    )}
                  </span>
                  <input
                    type="password"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={config?.chat.has_api_key ? '留空保留当前已保存的密钥' : 'sk-...'}
                    className={`${inputCls} font-mono`}
                  />
                </label>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        模型 ID
                      </span>
                      <button
                        type="button"
                        onClick={handleFetchModels}
                        disabled={loadingModels}
                        className="inline-flex items-center gap-1 text-[13px] hover:underline"
                        style={{ color: 'var(--dl-accent)' }}
                      >
                        {loadingModels ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                        拉取模型列表
                      </button>
                    </div>
                    <input
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      placeholder="gpt-4o / claude-sonnet-4-5 / deepseek-reasoner"
                      className={`${inputCls} font-mono`}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <span className="text-[13.5px] block" style={{ color: 'var(--dl-text-secondary)' }}>
                      上下文预算与最大轮次
                    </span>
                    <div className="flex gap-2">
                      <select
                        value={contextWindow}
                        onChange={(e) => setContextWindow(Number(e.target.value))}
                        className={inputCls}
                      >
                        <option value={128000}>128K</option>
                        <option value={256000}>256K</option>
                        <option value={512000}>512K</option>
                        <option value={1000000}>1M</option>
                      </select>
                      <input
                        type="number"
                        min={5}
                        max={160}
                        value={maxTurns}
                        onChange={(e) => setMaxTurns(Number(e.target.value))}
                        className={`${inputCls} w-24`}
                        title="最大工具执行轮次"
                      />
                    </div>
                  </div>
                </div>

                {models.length > 0 && (
                  <div className="rounded-2xl border p-3.5 space-y-2.5" style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}>
                    <div className="relative">
                      <Search className="h-4 w-4 absolute left-3 top-2.5" style={{ color: 'var(--dl-text-muted)' }} />
                      <input
                        value={modelSearch}
                        onChange={(e) => setModelSearch(e.target.value)}
                        placeholder={`筛选 ${models.length} 个模型…`}
                        className={`${inputCls} pl-9 py-2`}
                      />
                    </div>
                    <div className="max-h-36 overflow-y-auto flex flex-wrap gap-1.5">
                      {filteredModels.slice(0, 60).map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          onClick={() => setModel(m.id)}
                          className="rounded-lg px-2.5 py-1 text-[12.5px] font-mono border transition"
                          style={{
                            borderColor: model === m.id ? 'var(--dl-accent)' : 'var(--dl-border)',
                            background: model === m.id ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          {m.id}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="pt-2">
                  <button
                    type="button"
                    onClick={handleTest}
                    disabled={testing || saving}
                    className="inline-flex items-center gap-2 rounded-xl border px-4 py-2.5 text-[14px] font-medium transition hover:bg-[var(--dl-hover)]"
                    style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                  >
                    {testing && <Loader2 className="h-4 w-4 animate-spin" />}
                    保存并测试连通性
                  </button>
                </div>
              </div>
            )}

            {tab === 'image' && (
              <div className="space-y-4">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <h3 className="text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      独立科研生图模型
                    </h3>
                    <p className="text-[13.5px] mt-1" style={{ color: 'var(--dl-text-muted)' }}>
                      与对话推理模型独立双轨运行，切换互不影响。离线光栅图转 SVG 无需 API Key。
                    </p>
                  </div>
                </div>

                <label
                  className="flex items-center justify-between rounded-2xl border p-4 cursor-pointer"
                  style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
                >
                  <div>
                    <div className="text-[14px] font-medium">复用对话模型的 Base URL 与 API Key</div>
                    <div className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                      关闭后可单独配置生图接口地址与密钥
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    checked={imgReuse}
                    onChange={(e) => setImgReuse(e.target.checked)}
                    className="h-4 w-4"
                    style={{ accentColor: 'var(--dl-accent)' }}
                  />
                </label>

                {!imgReuse && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block space-y-1.5">
                      <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        生图 Base URL
                      </span>
                      <input
                        value={imgBaseUrl}
                        onChange={(e) => setImgBaseUrl(e.target.value)}
                        placeholder="https://api.openai.com/v1"
                        className={`${inputCls} font-mono`}
                      />
                    </label>
                    <label className="block space-y-1.5">
                      <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        生图 API Key
                      </span>
                      <input
                        type="password"
                        value={imgApiKey}
                        onChange={(e) => setImgApiKey(e.target.value)}
                        placeholder="留空保持不变"
                        className={`${inputCls} font-mono`}
                      />
                    </label>
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                        图像模型 ID
                      </span>
                      <button
                        type="button"
                        onClick={handleFetchImageModels}
                        disabled={loadingImgModels}
                        className="inline-flex items-center gap-1 text-[13px] hover:underline"
                        style={{ color: 'var(--dl-accent)' }}
                      >
                        {loadingImgModels ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                        拉取生图模型
                      </button>
                    </div>
                    <input
                      value={imgModel}
                      onChange={(e) => setImgModel(e.target.value)}
                      placeholder="gpt-image-1 / flux-pro / seedream"
                      className={`${inputCls} font-mono`}
                    />
                  </div>
                  <label className="block space-y-1.5">
                    <span className="text-[13.5px]" style={{ color: 'var(--dl-text-secondary)' }}>
                      默认出图比例
                    </span>
                    <select value={imgSize} onChange={(e) => setImgSize(e.target.value)} className={inputCls}>
                      <option value="1024x1024">1024×1024 (1:1)</option>
                      <option value="1536x1024">1536×1024 (3:2 横版)</option>
                      <option value="1024x1536">1024×1536 (2:3 竖版)</option>
                      <option value="1792x1024">1792×1024 (16:9 宽屏)</option>
                    </select>
                  </label>
                </div>

                {imageCandidates.length > 0 && (
                  <div className="max-h-32 overflow-y-auto flex flex-wrap gap-1.5 pt-1">
                    {imageCandidates.slice(0, 60).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setImgModel(m.id)}
                        className="rounded-lg border px-2.5 py-1 text-[12.5px] font-mono"
                        style={{
                          borderColor: imgModel === m.id ? 'var(--dl-accent)' : 'var(--dl-border)',
                          backgroundColor: imgModel === m.id ? 'var(--dl-accent-soft)' : 'var(--dl-subtle)',
                          color: 'var(--dl-text)',
                        }}
                      >
                        {m.id}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {tab === 'workspace' && (
              <div className="space-y-5">
                <div className="space-y-2">
                  <h3 className="text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    默认科研工作区路径
                  </h3>
                  <p className="text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    所有会话产物、代码脚本、论文源码与科学图表均保存在独立隔离目录中。
                  </p>
                  <div className="flex gap-2">
                    <input
                      value={workspaceDir}
                      onChange={(e) => setWorkspaceDir(e.target.value)}
                      className={`${inputCls} font-mono`}
                    />
                    {window.deeplabDesktop?.pickDirectory && (
                      <button
                        type="button"
                        onClick={async () => {
                          const picked = await window.deeplabDesktop?.pickDirectory();
                          if (picked) setWorkspaceDir(picked);
                        }}
                        className="inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-[13.5px] shrink-0"
                        style={{ borderColor: 'var(--dl-border-strong)' }}
                      >
                        <FolderOpen className="h-4 w-4" /> 选择
                      </button>
                    )}
                  </div>
                </div>

                {hardware && (
                  <div
                    className="rounded-2xl border p-4 space-y-2.5"
                    style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
                  >
                    <div className="text-[14px] font-semibold">本机算力与运行环境</div>
                    <div className="grid grid-cols-2 gap-3 text-[13.5px]">
                      <div>
                        <span style={{ color: 'var(--dl-text-muted)' }}>操作系统：</span>
                        <span>{hardware.os} ({hardware.arch})</span>
                      </div>
                      <div>
                        <span style={{ color: 'var(--dl-text-muted)' }}>Python：</span>
                        <span className="font-mono">{hardware.python}</span>
                      </div>
                      <div>
                        <span style={{ color: 'var(--dl-text-muted)' }}>处理器：</span>
                        <span>{hardware.cpu_count} 核心</span>
                      </div>
                      <div>
                        <span style={{ color: 'var(--dl-text-muted)' }}>GPU 加速：</span>
                        <span>{hardware.gpu_available ? hardware.gpu_name : 'CPU 模式'}</span>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {feedback && (
              <div
                className={`rounded-2xl border px-4 py-3 text-[13.5px] flex items-center gap-2 ${
                  feedback.ok
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                    : 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300'
                }`}
              >
                {feedback.ok && <CheckCircle2 className="h-4 w-4 shrink-0" />}
                <span>{feedback.text}</span>
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div
          className="flex items-center justify-end gap-2.5 px-6 py-4 border-t shrink-0"
          style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-card)' }}
        >
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border px-4 py-2 text-[14px] hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            关闭
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={saving}
            className="rounded-xl px-5 py-2 text-[14px] font-medium transition hover:opacity-90 disabled:opacity-50"
            style={{ background: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
          >
            {saving ? '保存中…' : '保存设置'}
          </button>
        </div>
      </div>
    </div>
  );
};
