import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Check,
  CheckCircle2,
  Cpu,
  Eye,
  FolderOpen,
  Image as ImageIcon,
  KeyRound,
  Keyboard,
  Loader2,
  Lock,
  Monitor,
  Moon,
  Palette,
  Play,
  Plug,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Server,
  Shield,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Terminal,
  Trash2,
  Users,
  Webhook,
  X,
} from 'lucide-react';
import { api } from '../api';
import {
  LifecycleHooksPanel,
  McpServersPanel,
  SecretsVaultPanel,
  ToolModelUsagePanel,
} from './HarnessInfraPanels';
import {
  ACCENT_SWATCHES,
  DEFAULT_APPEARANCE,
  THEME_PRESETS,
  type ThemeMode,
} from '../theme';
import type {
  AppearanceSettings,
  CliAgentInput,
  CliAgentPublic,
  CliPermissionMode,
  HardwareInfo,
  ModelProfileInput,
  PrivacyAuditEntry,
  PrivacyMode,
  PrivacyPreviewResult,
  PrivacySettings,
  PrivacyTermRule,
  PublicConfig,
  ToolModelSettings,
  VendorPreset,
} from '../types';

declare global {
  interface Window {
    deeplabDesktop?: {
      pickDirectory: () => Promise<string | null>;
      revealPath: (p: string) => void;
    };
  }
}

export type SettingsTab =
  | 'appearance'
  | 'chat'
  | 'pool'
  | 'cli'
  | 'usage'
  | 'mcp'
  | 'secrets'
  | 'hooks'
  | 'privacy'
  | 'image'
  | 'workspace'
  | 'shortcuts';

interface EditableCliAgent extends CliAgentInput {
  has_api_key?: boolean;
  api_key_preview?: string;
  detected?: boolean;
  resolved_path?: string;
  version?: string;
  install_hint?: string;
  models_text?: string;
}

const DEFAULT_PRIVACY: PrivacySettings = {
  mode: 'shield',
  send_no_train_headers: true,
  mask_file_paths: true,
  mask_pii: true,
  mask_bio_sequences: true,
  mask_smiles: false,
  mask_custom_terms: true,
  obfuscate_numbers: false,
  restore_in_response: true,
  custom_terms: [],
};

const DEFAULT_TOOL_MODEL: ToolModelSettings = {
  enabled: false,
  profile_id: 'primary',
  use_for_titles: true,
  use_for_knowledge_distill: true,
  use_for_side_chat: false,
  use_for_plan_revise: false,
};

interface EditableModelProfile extends ModelProfileInput {
  has_api_key?: boolean;
  api_key_preview?: string;
}

interface Props {
  open: boolean;
  initialTab?: SettingsTab;
  appVersion?: string;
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
  appVersion = '2.1.0-rc.1',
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

  // Multi-Model Pool state
  const [modelPool, setModelPool] = useState<EditableModelProfile[]>([]);
  const [testingPoolId, setTestingPoolId] = useState<string | null>(null);

  // External CLI Agents state
  const [cliAgents, setCliAgents] = useState<EditableCliAgent[]>([]);
  const [testingCliId, setTestingCliId] = useState<string | null>(null);
  const [refreshingCli, setRefreshingCli] = useState(false);

  // Research Privacy Shield & Tool Model state
  const [privacy, setPrivacy] = useState<PrivacySettings>(DEFAULT_PRIVACY);
  const [toolModel, setToolModel] = useState<ToolModelSettings>(DEFAULT_TOOL_MODEL);
  const [newTermText, setNewTermText] = useState('');
  const [newTermCategory, setNewTermCategory] = useState<PrivacyTermRule['category']>('compound');
  const [newTermAlias, setNewTermAlias] = useState('');
  const [simText, setSimText] = useState(
    '分析本机数据 C:\\Users\\Lab\\ProjectAlpha\\assay.csv：候选分子 Comp-X99 针对蛋白序列 MKWVTFISLLFLFSSAYSRGVFRR 的实测 IC50 = 0.0428 nM，联系人 lead@lab-institute.edu。',
  );
  const [simResult, setSimResult] = useState<PrivacyPreviewResult | null>(null);
  const [runningSim, setRunningSim] = useState(false);
  const [audits, setAudits] = useState<PrivacyAuditEntry[]>([]);

  const [models, setModels] = useState<{ id: string; is_image_candidate: boolean }[]>([]);
  const [imageModels, setImageModels] = useState<{ id: string; is_image_candidate: boolean }[]>([]);
  const [modelSearch, setModelSearch] = useState('');
  const [loadingModels, setLoadingModels] = useState(false);
  const [loadingImgModels, setLoadingImgModels] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [navSearch, setNavSearch] = useState('');
  const [rendered, setRendered] = useState(open);
  const [closing, setClosing] = useState(false);
  const navSearchRef = useRef<HTMLInputElement>(null);
  const contentScrollRef = useRef<HTMLDivElement>(null);

  // Smooth mount/unmount choreography
  useEffect(() => {
    if (open) {
      setRendered(true);
      setClosing(false);
      setNavSearch('');
    } else if (rendered) {
      setClosing(true);
      const t = window.setTimeout(() => {
        setRendered(false);
        setClosing(false);
      }, 175);
      return () => window.clearTimeout(t);
    }
  }, [open, rendered]);

  useEffect(() => {
    if (contentScrollRef.current) {
      contentScrollRef.current.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }, [tab]);

  const [loadWarning, setLoadWarning] = useState('');

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setFeedback(null);
      setLoadWarning('');
      api
        .listPrivacyAudits(15)
        .then((res) => setAudits(res.audits))
        .catch(() => setLoadWarning('部分审计记录或 CLI 状态读取失败，请稍后重试。'));
      api
        .listCliAgents()
        .then((res) => {
          setCliAgents(
            res.agents.map((a: CliAgentPublic) => ({
              id: a.id,
              name: a.name,
              kind: a.kind,
              executable: a.executable,
              enabled: a.enabled,
              default_model: a.default_model,
              models: a.models,
              models_text: (a.models || []).join(', '),
              permission_mode: a.permission_mode,
              effort: a.effort,
              role_hint: a.role_hint,
              api_key: '',
              api_key_env: a.api_key_env,
              base_url: a.base_url,
              base_url_env: a.base_url_env,
              extra_args: a.extra_args,
              extra_env: a.extra_env,
              command_template: a.command_template,
              timeout_sec: a.timeout_sec,
              is_local: a.is_local,
              has_api_key: a.has_api_key,
              api_key_preview: a.api_key_preview,
              detected: a.detected,
              resolved_path: a.resolved_path,
              version: a.version,
              install_hint: a.install_hint,
            })),
          );
        })
        .catch(() => setLoadWarning('部分审计记录或 CLI 状态读取失败，请稍后重试。'));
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
    setModelPool(
      (config.model_pool || []).map((m) => ({
        id: m.id,
        name: m.name,
        vendor: m.vendor,
        provider_type: m.provider_type,
        base_url: m.base_url,
        api_key: '',
        model: m.model,
        role_hint: m.role_hint,
        temperature: m.temperature,
        context_window: m.context_window,
        enabled: m.enabled,
        is_local: m.is_local,
        has_api_key: m.has_api_key,
        api_key_preview: m.api_key_preview,
      })),
    );
    setPrivacy({ ...DEFAULT_PRIVACY, ...(config.privacy || {}) });
    setToolModel({ ...DEFAULT_TOOL_MODEL, ...(config.tool_model || {}) });
  }, [config, open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (navSearch) {
          setNavSearch('');
          return;
        }
        onClose();
      } else if (e.key === '/' && document.activeElement?.tagName !== 'INPUT' && document.activeElement?.tagName !== 'TEXTAREA') {
        e.preventDefault();
        navSearchRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose, navSearch]);

  const readyCliCount = useMemo(() => cliAgents.filter((a) => a.detected && a.enabled).length, [cliAgents]);
  const enabledPoolCount = useMemo(() => modelPool.filter((m) => m.enabled).length, [modelPool]);

  const navGroups = useMemo(
    () => [
      {
        group: '常用设置',
        items: [
          {
            id: 'appearance' as SettingsTab,
            label: '外观与界面',
            subtitle: '主题预设、明暗模式、强调色、字号与启动过渡',
            keywords: 'theme light dark color accent font splash 主题 配色 浅色 深色 字体 启动 品牌',
            icon: <Palette className="h-4 w-4" />,
            badge: '',
          },
          {
            id: 'chat' as SettingsTab,
            label: '主对话模型',
            subtitle: 'OpenAI / Anthropic 兼容协议、上下文窗口与最大轮次',
            keywords: 'openai anthropic api key base url model token 主模型 密钥 接口',
            icon: <Plug className="h-4 w-4" />,
            badge: config?.chat.has_api_key ? '' : '待配置',
          },
          {
            id: 'workspace' as SettingsTab,
            label: '工作区与环境',
            subtitle: '默认沙箱目录、硬件算力（CPU/GPU）与运行环境诊断',
            keywords: 'workspace path folder gpu cpu python hardware 工作区 目录 算力 硬件 环境',
            icon: <Cpu className="h-4 w-4" />,
            badge: '',
          },
          {
            id: 'shortcuts' as SettingsTab,
            label: '快捷键',
            subtitle: '全局导航、工作台分屏与常用操作快捷键',
            keywords: 'shortcut hotkey keybind ctrl cmd 快捷键 键盘 面板 终端 旁白 设置',
            icon: <Keyboard className="h-4 w-4" />,
            badge: 'Ctrl+,',
          },
        ],
      },
      {
        group: '高级与集成',
        items: [
          {
            id: 'pool' as SettingsTab,
            label: '多模型池',
            subtitle: 'DeepSeek / GPT / Claude / Gemini / Ollama 多模型圆桌讨论',
            keywords: 'pool roundtable deepseek claude gpt gemini ollama 多模型 圆桌 头脑风暴',
            icon: <Users className="h-4 w-4" />,
            badge: enabledPoolCount > 0 ? `${enabledPoolCount}` : '',
          },
          {
            id: 'cli' as SettingsTab,
            label: 'CLI 工具',
            subtitle: '配置本机 Claude Code / Codex / OpenCode / Pi 等 CLI 引擎',
            keywords: 'cli claude code codex opencode pi agy bridge worktree 终端 代理 智能体',
            icon: <Terminal className="h-4 w-4" />,
            badge: readyCliCount > 0 ? `${readyCliCount} 就绪` : '',
          },
          {
            id: 'mcp' as SettingsTab,
            label: 'MCP 服务',
            subtitle: '标准 stdio / HTTP·SSE MCP 接入、工具发现与注入',
            keywords: 'mcp server stdio sse jsonrpc tools 工具 协议 扩展',
            icon: <Server className="h-4 w-4" />,
            badge: '',
          },
          {
            id: 'privacy' as SettingsTab,
            label: '密钥与隐私',
            subtitle: '零训练请求头、路径/序列/化合物脱敏与纯本地隔离',
            keywords: 'privacy shield mask local pii smiles fasta 隐私 脱敏 防泄露 本地 隔离 审计',
            icon: <ShieldCheck className="h-4 w-4" />,
            badge: privacy.mode === 'local_only' ? '纯本地' : privacy.mode === 'shield' ? '护盾中' : '',
          },
          {
            id: 'secrets' as SettingsTab,
            label: '凭据保险箱',
            subtitle: '只写不回显本机加密凭据库，安全注入并防输出泄露',
            keywords: 'secret vault key token password 密钥 保险箱 凭据 加密 脱敏',
            icon: <KeyRound className="h-4 w-4" />,
            badge: '只写',
          },
          {
            id: 'hooks' as SettingsTab,
            label: '生命周期 Hooks',
            subtitle: '任务与工具执行前后自动触发本机脚本或合规门控',
            keywords: 'hook lifecycle pre_tool post_turn script gate 钩子 脚本 校验 拦截',
            icon: <Webhook className="h-4 w-4" />,
            badge: '',
          },
          {
            id: 'usage' as SettingsTab,
            label: '分流与用量',
            subtitle: '轻量 Tool Model 成本分流与本机 Token / 费用仪表盘',
            keywords: 'usage token cost tool model budget 费用 用量 分流 统计 成本',
            icon: <Activity className="h-4 w-4" />,
            badge: toolModel.enabled ? '分流中' : '',
          },
          {
            id: 'image' as SettingsTab,
            label: '科研生图',
            subtitle: '学术机制图与配图生成模型参数配置',
            keywords: 'image figure flux gpt-image 生图 绘图 机制图 svg',
            icon: <ImageIcon className="h-4 w-4" />,
            badge: '',
          },
        ],
      },
    ],
    [config?.chat.has_api_key, enabledPoolCount, readyCliCount, privacy.mode, toolModel.enabled],
  );

  const filteredNavGroups = useMemo(() => {
    const q = navSearch.trim().toLowerCase();
    if (!q) return navGroups;
    return navGroups
      .map((g) => ({
        ...g,
        items: g.items.filter((it) => `${it.label} ${it.subtitle} ${it.keywords}`.toLowerCase().includes(q)),
      }))
      .filter((g) => g.items.length > 0);
  }, [navGroups, navSearch]);

  const activeNavMeta = useMemo(() => {
    for (const g of navGroups) {
      const hit = g.items.find((it) => it.id === tab);
      if (hit) return hit;
    }
    return navGroups[0].items[0];
  }, [navGroups, tab]);

  useEffect(() => {
    if (!navSearch.trim()) return;
    const allVisible = filteredNavGroups.flatMap((g) => g.items);
    if (allVisible.length > 0 && !allVisible.some((it) => it.id === tab)) {
      setTab(allVisible[0].id);
    }
  }, [navSearch, filteredNavGroups, tab]);

  if (!rendered) return null;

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

  const addPresetModel = (preset: VendorPreset) => {
    const suffix = Math.random().toString(36).slice(2, 6);
    setModelPool((prev) => [
      ...prev,
      {
        id: `${preset.vendor}_${suffix}`,
        name: `${preset.label} · ${preset.default_model}`,
        vendor: preset.vendor,
        provider_type: preset.provider_type,
        base_url: preset.base_url,
        api_key: '',
        model: preset.default_model,
        role_hint: preset.role_hint,
        temperature: 0.35,
        context_window: 128000,
        enabled: true,
        is_local: preset.is_local,
        has_api_key: preset.is_local,
      },
    ]);
  };

  const updatePoolItem = (id: string, patch: Partial<EditableModelProfile>) => {
    setModelPool((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  };

  const handleTestPoolItem = async (item: EditableModelProfile) => {
    setTestingPoolId(item.id);
    setFeedback(null);
    try {
      const res = await api.testPoolModel({
        profile_id: config?.model_pool?.some((m) => m.id === item.id) ? item.id : undefined,
        provider_type: item.provider_type,
        base_url: item.base_url,
        api_key: item.api_key?.trim() || undefined,
        model: item.model,
      });
      setFeedback({ ok: true, text: `模型「${item.name}」连接成功 (${res.model})：${res.reply}` });
    } catch (e: any) {
      setFeedback({ ok: false, text: `模型「${item.name}」测试失败：${e.message}` });
    } finally {
      setTestingPoolId(null);
    }
  };

  const handleRunPrivacyPreview = async () => {
    if (!simText.trim()) return;
    setRunningSim(true);
    try {
      const res = await api.previewPrivacy({
        text: simText,
        target_url: 'https://api.deepseek.com/v1',
        privacy,
      });
      setSimResult(res);
    } catch (e: any) {
      setFeedback({ ok: false, text: e.message || '脱敏演练失败' });
    } finally {
      setRunningSim(false);
    }
  };

  const handleAddPrivacyTerm = () => {
    const cleaned = newTermText.trim();
    if (!cleaned) return;
    setPrivacy((prev) => ({
      ...prev,
      custom_terms: [
        ...prev.custom_terms.filter((t) => t.term.toLowerCase() !== cleaned.toLowerCase()),
        { term: cleaned, category: newTermCategory, alias: newTermAlias.trim() },
      ],
    }));
    setNewTermText('');
    setNewTermAlias('');
  };

  const updateCliItem = (id: string, patch: Partial<EditableCliAgent>) => {
    setCliAgents((prev) => prev.map((a) => (a.id === id ? { ...a, ...patch } : a)));
  };

  const addCustomCliAgent = () => {
    const suffix = Math.random().toString(36).slice(2, 6);
    setCliAgents((prev) => [
      ...prev,
      {
        id: `custom_${suffix}`,
        name: `自定义 CLI Agent`,
        kind: 'custom',
        executable: '',
        enabled: true,
        default_model: '',
        models: [],
        models_text: '',
        permission_mode: 'workspace',
        effort: 'high',
        role_hint: '自定义科研 CLI / 科学计算工具编排',
        api_key: '',
        api_key_env: 'OPENAI_API_KEY',
        base_url: '',
        base_url_env: 'OPENAI_BASE_URL',
        extra_args: [],
        extra_env: {},
        command_template: '--model {model}',
        timeout_sec: 600,
        is_local: false,
      },
    ]);
  };

  const handleRefreshCli = async () => {
    setRefreshingCli(true);
    try {
      const res = await api.refreshCliAgents();
      const map = new Map(res.agents.map((a) => [a.id, a]));
      setCliAgents((prev) =>
        prev.map((item) => {
          const fresh = map.get(item.id);
          return fresh
            ? {
                ...item,
                detected: fresh.detected,
                resolved_path: fresh.resolved_path,
                version: fresh.version,
              }
            : item;
        }),
      );
      const count = res.agents.filter((a) => a.detected).length;
      setFeedback({ ok: true, text: `已重新扫描本机环境，检测到 ${count} 个可用 CLI 智能体。` });
    } catch (e: any) {
      setFeedback({ ok: false, text: e.message || '刷新探测失败' });
    } finally {
      setRefreshingCli(false);
    }
  };

  const handleTestCli = async (agent: EditableCliAgent) => {
    setTestingCliId(agent.id);
    setFeedback(null);
    try {
      const res = await api.testCliAgent(agent.id, false);
      setFeedback({
        ok: true,
        text: `已检测到「${res.name}」(${res.version || 'installed'})：${res.resolved_path}`,
      });
    } catch (e: any) {
      setFeedback({ ok: false, text: `检测失败：${e.message}` });
    } finally {
      setTestingCliId(null);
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
        model_pool: modelPool.map((m) => ({
          id: m.id,
          name: m.name.trim() || m.model,
          vendor: m.vendor,
          provider_type: m.provider_type,
          base_url: m.base_url.trim(),
          ...(m.api_key?.trim() ? { api_key: m.api_key.trim() } : {}),
          model: m.model.trim(),
          role_hint: m.role_hint.trim(),
          temperature: m.temperature,
          context_window: m.context_window,
          enabled: m.enabled,
          is_local: m.is_local,
        })),
        ...(cliAgents.length > 0
          ? {
              cli_agents: cliAgents.map((a) => ({
                id: a.id,
                name: a.name.trim() || a.id,
                kind: a.kind,
                executable: (a.executable || '').trim(),
                enabled: a.enabled,
                default_model: (a.default_model || '').trim(),
                models: (a.models_text ?? (a.models || []).join(','))
                  .split(/[,，\n]/)
                  .map((s) => s.trim())
                  .filter(Boolean),
                permission_mode: a.permission_mode,
                effort: a.effort,
                role_hint: (a.role_hint || '').trim(),
                ...(a.api_key?.trim() ? { api_key: a.api_key.trim() } : {}),
                api_key_env: (a.api_key_env || '').trim(),
                base_url: (a.base_url || '').trim(),
                base_url_env: (a.base_url_env || '').trim(),
                extra_args: a.extra_args || [],
                extra_env: a.extra_env || {},
                command_template: (a.command_template || '').trim(),
                timeout_sec: a.timeout_sec || 600,
                is_local: a.is_local,
              })),
            }
          : {}),
        privacy,
        tool_model: toolModel,
        default_workspace: workspaceDir,
        theme: themeMode,
        appearance,
      });
      onSaved(res.config);
      setApiKey('');
      setImgApiKey('');
      setFeedback({ ok: true, text: '外观、多模型池、CLI 智能体与隐私护盾设置均已保存生效。' });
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

  return (
    <div
      className={`fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-3 sm:p-5 ${
        closing ? 'dl-overlay-out' : 'dl-overlay-in'
      }`}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="ProbeLab 设置中心"
        onClick={(e) => e.stopPropagation()}
        className={`dl-popover w-full max-w-[980px] h-[86vh] max-h-[820px] rounded-xl overflow-hidden flex flex-col ${
          closing ? 'dl-sheet-out' : 'dl-sheet-in'
        }`}
      >
        {/* 2-Column Settings Shell */}
        <div className="flex-1 min-h-0 flex flex-col sm:flex-row">
          {/* Left Searchable Grouped Rail */}
          <aside
            className="sm:w-[236px] shrink-0 flex flex-col border-b sm:border-b-0 sm:border-r select-none"
            style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-sidebar)' }}
          >
            <div className="px-4 pt-4 pb-2.5 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[16px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
                  设置中心
                </div>
                <div
                  data-testid="settings-app-version"
                  className="text-[11px] font-mono mt-0.5"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  ProbeLab v{appVersion}
                </div>
              </div>
              <span className="text-[11px] font-mono px-1.5 py-0.5 rounded-md border shrink-0" style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-muted)' }}>
                Ctrl+,
              </span>
            </div>

            {/* Instant Settings Filter Bar */}
            <div className="px-3 pb-3">
              <div
                className="flex items-center gap-2 rounded-xl border px-2.5 py-1.5 transition focus-within:border-[var(--dl-accent)]"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
              >
                <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                <input
                  ref={navSearchRef}
                  type="text"
                  value={navSearch}
                  onChange={(e) => setNavSearch(e.target.value)}
                  placeholder="搜索设置、CLI、隐私…"
                  className="flex-1 min-w-0 bg-transparent text-[13px] outline-none"
                  style={{ color: 'var(--dl-text)' }}
                />
                {navSearch && (
                  <button
                    type="button"
                    onClick={() => setNavSearch('')}
                    className="opacity-65 hover:opacity-100"
                    style={{ color: 'var(--dl-text-muted)' }}
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            <nav className="flex-1 overflow-y-auto px-2.5 pb-3 space-y-4">
              {filteredNavGroups.length === 0 ? (
                <div className="px-3 py-6 text-center text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  未找到匹配的设置分组
                </div>
              ) : (
                filteredNavGroups.map((grp) => (
                  <div key={grp.group} className="space-y-0.5">
                    <div
                      className="px-2.5 pb-1 text-[11px] font-medium tracking-wide"
                      style={{ color: 'var(--dl-text-muted)' }}
                    >
                      {grp.group}
                    </div>
                    {grp.items.map((item) => {
                      const active = tab === item.id;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => setTab(item.id)}
                          className="dl-interactive relative w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-[13.5px] whitespace-nowrap text-left hover:bg-[var(--dl-hover)]"
                          style={{
                            backgroundColor: active ? 'var(--dl-accent-soft)' : 'transparent',
                            color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          {active && (
                            <span
                              className="absolute left-0.5 top-2 bottom-2 w-[3px] rounded-full"
                              style={{ backgroundColor: 'var(--dl-accent)' }}
                            />
                          )}
                          <span className="flex items-center gap-2.5 min-w-0">
                            <span style={{ color: active ? 'var(--dl-accent)' : 'var(--dl-text-muted)' }}>
                              {item.icon}
                            </span>
                            <span className="truncate">{item.label}</span>
                          </span>
                          {item.badge && (
                            <span
                              className="text-[10.5px] px-1.5 py-0.5 rounded-full shrink-0"
                              style={{
                                backgroundColor:
                                  item.badge === '待配置'
                                    ? 'rgba(245, 158, 11, 0.16)'
                                    : active
                                      ? 'var(--dl-card)'
                                      : 'var(--dl-subtle)',
                                color: item.badge === '待配置' ? '#d97706' : 'var(--dl-text-muted)',
                              }}
                            >
                              {item.badge}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                ))
              )}
            </nav>
          </aside>

          {/* Right Settings Detail Column */}
          <div className="flex-1 min-w-0 flex flex-col">
            {/* Contextual Sticky Section Header */}
            <div
              className="flex items-center justify-between gap-3 px-6 py-4 border-b shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2 text-[16px] font-semibold tracking-tight" style={{ color: 'var(--dl-text)' }}>
                  <span style={{ color: 'var(--dl-accent)' }}>{activeNavMeta.icon}</span>
                  <span>{activeNavMeta.label}</span>
                </div>
                <p className="text-[12.5px] mt-0.5 truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  {activeNavMeta.subtitle}
                </p>
              </div>
              <button
                type="button"
                aria-label="关闭设置"
                onClick={onClose}
                className="dl-interactive h-8 w-8 rounded-full flex items-center justify-center hover:bg-[var(--dl-hover)] shrink-0"
                style={{ color: 'var(--dl-text-secondary)' }}
              >
                <X className="h-[18px] w-[18px]" />
              </button>
            </div>

            {/* Tab Pane — single centered column (max 880px) with consistent hairline cards */}
            <div ref={contentScrollRef} className="flex-1 overflow-y-auto px-5 py-5">
              <div key={tab} className="dl-tab-swap max-w-[880px] mx-auto space-y-5">
            {loadWarning && (
              <div
                role="status"
                className="rounded-lg border px-3.5 py-2 text-[12.5px] dl-status-warn flex items-center justify-between gap-2"
              >
                <span>{loadWarning}</span>
                <button
                  type="button"
                  onClick={() => setLoadWarning('')}
                  className="text-[12px] opacity-75 hover:opacity-100"
                >
                  关闭
                </button>
              </div>
            )}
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
                          className="flex items-center justify-center gap-2 rounded-xl py-3 px-3 border text-[14px]"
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
                          className="rounded-xl p-3.5 border text-left space-y-2.5 hover:border-[var(--dl-border-strong)]"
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
                          className="h-8 w-8 rounded-full flex items-center justify-center transition-colors border border-transparent hover:border-[var(--dl-border-strong)]"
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
                        placeholder="严谨、可复现的科研工作台"
                        className={inputCls}
                      />
                    </label>
                  </div>

                  <div
                    className="rounded-xl p-4 border flex flex-wrap items-center justify-between gap-3"
                    style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}
                  >
                    <div className="space-y-0.5">
                      <div className="text-[14px] font-medium flex items-center gap-2" style={{ color: 'var(--dl-text)' }}>
                        <SlidersHorizontal className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                        启动过渡画面
                      </div>
                      <div className="text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                        默认关闭，开启后在应用启动时显示简洁淡入标题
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
                    兼容 OpenAI / Anthropic 接口，支持云端中转及用户自备本机 OpenAI 兼容服务。
                  </p>
                  <div
                    data-testid="local-openai-hint"
                    className="mt-2.5 rounded-xl border px-3 py-2 text-[12px] leading-relaxed"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text-secondary)' }}
                  >
                    <strong style={{ color: 'var(--dl-text)' }}>连接自备本机服务（如 llama.cpp / Ollama）：</strong>
                    先自行启动本地 OpenAI 兼容服务（例如 <span className="font-mono">llama-server --host 127.0.0.1 --port 8080</span>），
                    再将下方接口协议设为「OpenAI 兼容」、API Base URL 填为{' '}
                    <span className="font-mono">http://127.0.0.1:8080/v1</span>（Ollama 默认{' '}
                    <span className="font-mono">http://127.0.0.1:11434/v1</span>）并填写对应模型 ID（本机回环地址的 API Key 可留空）。便携包不包含任何模型权重或推理程序。
                  </div>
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
                  <div className="rounded-xl border p-3.5 space-y-2.5" style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-subtle)' }}>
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
                  className="flex items-center justify-between rounded-xl border p-4 cursor-pointer"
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

            {tab === 'pool' && (
              <div className="space-y-5">
                <div className="space-y-1.5">
                  <h3 className="text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    多模型讨论池（用于头脑风暴与对话圆桌）
                  </h3>
                  <p className="text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    可同时配置 DeepSeek、GPT、Claude、Gemini、通义千问及本机 Ollama 模型，并分配专属科研研讨角色。
                  </p>
                </div>

                {/* One-click Vendor Presets */}
                <div className="space-y-2">
                  <div className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                    快速添加主流模型预设
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {(config?.vendor_presets || []).map((preset) => (
                      <button
                        key={preset.vendor}
                        type="button"
                        onClick={() => addPresetModel(preset)}
                        className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[13px] transition hover:bg-[var(--dl-hover)]"
                        style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                      >
                        <Plus className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                        <span>{preset.label}</span>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Pool Cards */}
                {modelPool.length === 0 ? (
                  <div
                    className="rounded-xl border border-dashed p-6 text-center space-y-1.5"
                    style={{ borderColor: 'var(--dl-border-strong)' }}
                  >
                    <div className="text-[14px] font-medium" style={{ color: 'var(--dl-text)' }}>
                      尚未添加扩展模型
                    </div>
                    <p className="text-[13px]" style={{ color: 'var(--dl-text-muted)' }}>
                      点击上方按钮即可快速添加 DeepSeek、GPT、Claude 或本机 Ollama，保存后即可在头脑风暴与平时对话中勾选并发讨论。
                    </p>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {modelPool.map((item) => (
                      <div
                        key={item.id}
                        className="rounded-xl border p-4 space-y-3"
                        style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0 flex-1">
                            <input
                              type="checkbox"
                              checked={item.enabled}
                              onChange={(e) => updatePoolItem(item.id, { enabled: e.target.checked })}
                              style={{ accentColor: 'var(--dl-accent)' }}
                              title="启用参与圆桌讨论"
                            />
                            <input
                              value={item.name}
                              onChange={(e) => updatePoolItem(item.id, { name: e.target.value })}
                              placeholder="模型显示名称"
                              className="bg-transparent text-[14.5px] font-semibold outline-none flex-1 min-w-[140px]"
                              style={{ color: 'var(--dl-text)' }}
                            />
                            {item.is_local && (
                              <span className="text-[11.5px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                                本机零外发
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={testingPoolId === item.id}
                              onClick={() => void handleTestPoolItem(item)}
                              className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12.5px] transition hover:bg-[var(--dl-hover)]"
                              style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                            >
                              {testingPoolId === item.id ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Play className="h-3 w-3" />
                              )}
                              测试
                            </button>
                            <button
                              type="button"
                              onClick={() => setModelPool((prev) => prev.filter((m) => m.id !== item.id))}
                              className="p-1.5 rounded-lg hover:text-rose-500 transition"
                              style={{ color: 'var(--dl-text-muted)' }}
                              title="移除该模型"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          <label className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              模型 ID
                            </span>
                            <input
                              value={item.model}
                              onChange={(e) => updatePoolItem(item.id, { model: e.target.value })}
                              placeholder="deepseek-reasoner / gpt-4o / claude-3-7-sonnet..."
                              className={`${inputCls} font-mono !py-2 !text-[13px]`}
                            />
                          </label>
                          <label className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              接口协议
                            </span>
                            <select
                              value={item.provider_type}
                              onChange={(e) =>
                                updatePoolItem(item.id, {
                                  provider_type: e.target.value as 'openai' | 'anthropic',
                                })
                              }
                              className={`${inputCls} !py-2 !text-[13px]`}
                            >
                              <option value="openai">OpenAI 兼容 (DeepSeek/GPT/Gemini/Ollama)</option>
                              <option value="anthropic">Anthropic (Claude)</option>
                            </select>
                          </label>
                          <label className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              Base URL
                            </span>
                            <input
                              value={item.base_url}
                              onChange={(e) => updatePoolItem(item.id, { base_url: e.target.value })}
                              className={`${inputCls} font-mono !py-2 !text-[13px]`}
                            />
                          </label>
                          <label className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              API Key {item.has_api_key ? `(${item.api_key_preview || '已保存/本机免填'})` : ''}
                            </span>
                            <input
                              type="password"
                              value={item.api_key || ''}
                              onChange={(e) => updatePoolItem(item.id, { api_key: e.target.value })}
                              placeholder={item.is_local ? '本机模型无需密钥' : item.has_api_key ? '留空保持已保存密钥' : 'sk-...'}
                              className={`${inputCls} font-mono !py-2 !text-[13px]`}
                            />
                          </label>
                        </div>

                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            圆桌研讨角色设定
                          </span>
                          <input
                            value={item.role_hint}
                            onChange={(e) => updatePoolItem(item.id, { role_hint: e.target.value })}
                            placeholder="如：深度数学推演 / 严苛同行评议 / 跨学科机理创新"
                            className={`${inputCls} !py-2 !text-[13px]`}
                          />
                        </label>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {tab === 'cli' && (
              <div className="space-y-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <h3 className="text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                      本机 CLI 智能体与科学计算桥接
                    </h3>
                    <p className="text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                      直接在 ProbeLab 输入框与头脑风暴圆桌中调用本机 Claude Code、Codex、OpenCode、AGY、Pi 等 CLI，可留空复用本机登录或填写独立 API Key；CLI 调起 DFT / MD / PyMOL 等本机工具生成的图件与结构将自动同步到右侧分屏预览。
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      disabled={refreshingCli}
                      onClick={() => void handleRefreshCli()}
                      className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-[13px] transition hover:bg-[var(--dl-hover)]"
                      style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${refreshingCli ? 'animate-spin' : ''}`} />
                      重新探测
                    </button>
                    <button
                      type="button"
                      onClick={addCustomCliAgent}
                      className="dl-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-[13px] font-medium whitespace-nowrap"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      自定义 CLI
                    </button>
                  </div>
                </div>

                {/* ProbeLab Bridge Info Banner */}
                <div
                  className="rounded-xl border p-3.5 space-y-1.5 text-[12.5px]"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                >
                  <div className="font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                    <Terminal className="h-3.5 w-3.5" style={{ color: 'var(--dl-accent)' }} />
                    ProbeLab Bridge 已启用（自动向 CLI 进程注入桥接上下文）
                  </div>
                  <div className="font-mono text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                    工作区 `.probelab/bridge.json` · 文献检索 `/api/bridge/literature` · 产物推送 `/api/bridge/artifacts` · 隐私脱敏 `/api/bridge/privacy/sanitize`
                  </div>
                </div>

                <div className="space-y-3">
                  {cliAgents.map((agent) => (
                    <div
                      key={agent.id}
                      className="rounded-xl border p-4 space-y-3"
                      style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0 flex-1">
                          <input
                            type="checkbox"
                            checked={agent.enabled}
                            onChange={(e) => updateCliItem(agent.id, { enabled: e.target.checked })}
                            style={{ accentColor: 'var(--dl-accent)' }}
                            title="在模型选择器与圆桌中启用"
                          />
                          <input
                            value={agent.name}
                            onChange={(e) => updateCliItem(agent.id, { name: e.target.value })}
                            className="bg-transparent text-[14.5px] font-semibold outline-none min-w-[120px]"
                            style={{ color: 'var(--dl-text)' }}
                          />
                          <span
                            className={`text-[11.5px] px-2 py-0.5 rounded-full ${
                              agent.detected
                                ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                                : 'bg-amber-500/15 text-amber-700 dark:text-amber-300'
                            }`}
                          >
                            {agent.detected ? `已探测 ${agent.version || ''}` : '未检测到'}
                          </span>
                        </div>

                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={testingCliId === agent.id}
                            onClick={() => void handleTestCli(agent)}
                            className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[12.5px] hover:bg-[var(--dl-hover)]"
                            style={{ borderColor: 'var(--dl-border)', color: 'var(--dl-text-secondary)' }}
                          >
                            {testingCliId === agent.id ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Play className="h-3 w-3" />
                            )}
                            探测
                          </button>
                          {agent.kind === 'custom' && (
                            <button
                              type="button"
                              onClick={() => setCliAgents((prev) => prev.filter((a) => a.id !== agent.id))}
                              className="p-1.5 rounded-lg hover:text-rose-500"
                              style={{ color: 'var(--dl-text-muted)' }}
                              title="移除自定义 CLI"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </div>

                      {agent.resolved_path ? (
                        <div className="text-[12px] font-mono truncate" style={{ color: 'var(--dl-text-muted)' }}>
                          路径：{agent.resolved_path}
                        </div>
                      ) : agent.install_hint ? (
                        <div className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                          安装提示：<code className="font-mono">{agent.install_hint}</code>
                        </div>
                      ) : null}

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            默认模型 ID
                          </span>
                          <input
                            value={agent.default_model}
                            onChange={(e) => updateCliItem(agent.id, { default_model: e.target.value })}
                            placeholder="留空则跟随本机 CLI 默认配置"
                            className={`${inputCls} font-mono !py-2 !text-[13px]`}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            可选模型清单（逗号分隔）
                          </span>
                          <input
                            value={agent.models_text ?? (agent.models || []).join(', ')}
                            onChange={(e) => updateCliItem(agent.id, { models_text: e.target.value })}
                            placeholder="claude-sonnet-4-6, claude-opus-4-6"
                            className={`${inputCls} font-mono !py-2 !text-[13px]`}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            独立 API Key（可选，留空复用本机登录）{agent.has_api_key ? ` · ${agent.api_key_preview}` : ''}
                          </span>
                          <input
                            type="password"
                            value={agent.api_key || ''}
                            onChange={(e) => updateCliItem(agent.id, { api_key: e.target.value })}
                            placeholder={agent.has_api_key ? '留空保持已保存密钥' : `注入到 ${agent.api_key_env || 'OPENAI_API_KEY'}`}
                            className={`${inputCls} font-mono !py-2 !text-[13px]`}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            自定义 Base URL（可选，注入 {agent.base_url_env || 'OPENAI_BASE_URL'}）
                          </span>
                          <input
                            value={agent.base_url}
                            onChange={(e) => updateCliItem(agent.id, { base_url: e.target.value })}
                            placeholder="留空走官方/本机配置（如中转或 DeepSeek 地址）"
                            className={`${inputCls} font-mono !py-2 !text-[13px]`}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            默认执行权限
                          </span>
                          <select
                            value={agent.permission_mode}
                            onChange={(e) =>
                              updateCliItem(agent.id, { permission_mode: e.target.value as CliPermissionMode })
                            }
                            className={`${inputCls} !py-2 !text-[13px]`}
                          >
                            <option value="ask">只读规划 / 审批 (Ask)</option>
                            <option value="workspace">工作区自主读写 (Workspace)</option>
                            <option value="full_access">完全本机工具权限 (Full Access)</option>
                          </select>
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                            可执行文件路径覆盖（留空自动探测）
                          </span>
                          <input
                            value={agent.executable}
                            onChange={(e) => updateCliItem(agent.id, { executable: e.target.value })}
                            placeholder={agent.resolved_path || '自动从系统 PATH 查找'}
                            className={`${inputCls} font-mono !py-2 !text-[13px]`}
                          />
                        </label>
                      </div>

                      {agent.kind === 'custom' && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          <label className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              命令参数模板（支持 {'{model}'} / {'{prompt}'} / {'{cwd}'}）
                            </span>
                            <input
                              value={agent.command_template || ''}
                              onChange={(e) => updateCliItem(agent.id, { command_template: e.target.value })}
                              placeholder="--model {model} -p {prompt}"
                              className={`${inputCls} font-mono !py-2 !text-[13px]`}
                            />
                          </label>
                          <label className="block space-y-1">
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              密钥环境变量名
                            </span>
                            <input
                              value={agent.api_key_env}
                              onChange={(e) => updateCliItem(agent.id, { api_key_env: e.target.value })}
                              placeholder="OPENAI_API_KEY / DEEPSEEK_API_KEY"
                              className={`${inputCls} font-mono !py-2 !text-[13px]`}
                            />
                          </label>
                        </div>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <input
                          value={agent.role_hint}
                          onChange={(e) => updateCliItem(agent.id, { role_hint: e.target.value })}
                          placeholder="圆桌研讨角色设定…"
                          className={`${inputCls} flex-1 min-w-[200px] !py-1.5 !text-[12.5px]`}
                        />
                        <label className="inline-flex items-center gap-1.5 text-[12.5px] cursor-pointer" style={{ color: 'var(--dl-text-secondary)' }}>
                          <input
                            type="checkbox"
                            checked={agent.is_local}
                            onChange={(e) => updateCliItem(agent.id, { is_local: e.target.checked })}
                            style={{ accentColor: 'var(--dl-accent)' }}
                          />
                          <span>本机私有模型（允许在纯本地隐私模式下运行）</span>
                        </label>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {tab === 'privacy' && (
              <div className="space-y-5">
                <div className="space-y-1.5">
                  <h3 className="text-[15.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    科研数据隐私护盾（防外发泄漏与防训练保护）
                  </h3>
                  <p className="text-[13.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                    所有外发至外部云端大模型的提示词均会在本机完成可逆脱敏伪装，模型回复后再自动本地还原，未发表科研实体与本机路径绝不暴露。
                  </p>
                </div>

                {/* 3 Privacy Modes */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  {(
                    [
                      {
                        id: 'shield',
                        title: '双向可逆脱敏伪装',
                        desc: '推荐：自动将保密词、路径、序列替换为中性占位符，返回后本地还原',
                        icon: <ShieldCheck className="h-4 w-4 text-emerald-500" />,
                      },
                      {
                        id: 'local_only',
                        title: '纯本地硬隔离',
                        desc: '最高密级：硬拦截一切外部云端模型请求，仅允许本机 Ollama/vLLM',
                        icon: <Lock className="h-4 w-4 text-amber-500" />,
                      },
                      {
                        id: 'off',
                        title: '标准直连',
                        desc: '关闭脱敏改写，适合完全公开的文献检索与通用代码任务',
                        icon: <Shield className="h-4 w-4 opacity-60" />,
                      },
                    ] as { id: PrivacyMode; title: string; desc: string; icon: React.ReactNode }[]
                  ).map((m) => {
                    const active = privacy.mode === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setPrivacy((p) => ({ ...p, mode: m.id }))}
                        className="rounded-xl border p-3.5 text-left space-y-1.5 transition"
                        style={{
                          borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                          backgroundColor: active ? 'var(--dl-accent-soft)' : 'var(--dl-card)',
                        }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="flex items-center gap-1.5 text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                            {m.icon}
                            {m.title}
                          </span>
                          {active && <Check className="h-4 w-4 shrink-0" style={{ color: 'var(--dl-accent)' }} />}
                        </div>
                        <p className="text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-secondary)' }}>
                          {m.desc}
                        </p>
                      </button>
                    );
                  })}
                </div>

                {/* Granular Protection Switches */}
                <div
                  className="rounded-xl border p-4 space-y-2.5"
                  style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                >
                  <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    脱敏与防训练规则
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {(
                      [
                        ['send_no_train_headers', '附加零存储 / 拒绝训练请求头 (store=false / X-No-Train)'],
                        ['mask_custom_terms', '伪装自定义保密词库（化合物/课题代号/未公开方法）'],
                        ['mask_file_paths', '脱敏本机绝对文件路径 (C:\\Users\\... / /home/...)'],
                        ['mask_pii', '脱敏个人与机构信息（邮箱、手机号、非本机 IP）'],
                        ['mask_bio_sequences', '脱敏长生物序列（≥24 位 DNA / 蛋白氨基酸序列）'],
                        ['mask_smiles', '脱敏 SMILES 化学分子结构式'],
                        ['obfuscate_numbers', '脱敏高精度未发表实验数值（≥3 位小数）'],
                        ['restore_in_response', '云端返回后自动在本机无损还原占位符'],
                      ] as [keyof PrivacySettings, string][]
                    ).map(([key, label]) => (
                      <label
                        key={key}
                        className="flex items-start gap-2 text-[13px] cursor-pointer py-1"
                        style={{ color: 'var(--dl-text-secondary)' }}
                      >
                        <input
                          type="checkbox"
                          checked={Boolean(privacy[key])}
                          onChange={(e) => setPrivacy((p) => ({ ...p, [key]: e.target.checked }))}
                          className="mt-0.5"
                          style={{ accentColor: 'var(--dl-accent)' }}
                        />
                        <span>{label}</span>
                      </label>
                    ))}
                  </div>
                </div>

                {/* Custom Confidential Term Vault */}
                <div className="space-y-2.5">
                  <div className="text-[13.5px] font-semibold" style={{ color: 'var(--dl-text)' }}>
                    自定义保密词库（未发表化合物、样本代号、实验室名）
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                    <input
                      value={newTermText}
                      onChange={(e) => setNewTermText(e.target.value)}
                      placeholder="原始敏感词（如 Comp-X99）"
                      className={`${inputCls} sm:col-span-4 !py-2 !text-[13px]`}
                    />
                    <select
                      value={newTermCategory}
                      onChange={(e) => setNewTermCategory(e.target.value as PrivacyTermRule['category'])}
                      className={`${inputCls} sm:col-span-3 !py-2 !text-[13px]`}
                    >
                      <option value="compound">化合物/材料</option>
                      <option value="project">课题代号</option>
                      <option value="method">未公开方法</option>
                      <option value="entity">机构/样本</option>
                      <option value="custom">自定义</option>
                    </select>
                    <input
                      value={newTermAlias}
                      onChange={(e) => setNewTermAlias(e.target.value)}
                      placeholder="可选伪装别名（留空自动编号）"
                      className={`${inputCls} sm:col-span-3 !py-2 !text-[13px]`}
                    />
                    <button
                      type="button"
                      onClick={handleAddPrivacyTerm}
                      className="sm:col-span-2 rounded-xl text-[13px] font-medium px-3 py-2"
                      style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                    >
                      添加
                    </button>
                  </div>

                  {privacy.custom_terms.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {privacy.custom_terms.map((rule) => (
                        <span
                          key={rule.term}
                          className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px]"
                          style={{
                            borderColor: 'var(--dl-border-strong)',
                            backgroundColor: 'var(--dl-card)',
                            color: 'var(--dl-text)',
                          }}
                        >
                          <span className="font-medium">{rule.term}</span>
                          <span style={{ color: 'var(--dl-text-muted)' }}>→</span>
                          <span className="font-mono text-[12px]" style={{ color: 'var(--dl-accent)' }}>
                            {rule.alias || `[${rule.category.toUpperCase()}]`}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setPrivacy((p) => ({
                                ...p,
                                custom_terms: p.custom_terms.filter((t) => t.term !== rule.term),
                              }))
                            }
                            className="opacity-60 hover:opacity-100"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Live Privacy Shield Simulator */}
                <div
                  className="rounded-xl border p-4 space-y-3"
                  style={{ borderColor: 'var(--dl-border-strong)', backgroundColor: 'var(--dl-card)' }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13.5px] font-semibold flex items-center gap-1.5" style={{ color: 'var(--dl-text)' }}>
                      <Eye className="h-4 w-4" style={{ color: 'var(--dl-accent)' }} />
                      实时脱敏演练箱（本地模拟，不产生任何外发请求）
                    </span>
                    <button
                      type="button"
                      disabled={runningSim}
                      onClick={() => void handleRunPrivacyPreview()}
                      className="inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-[13px] font-medium"
                      style={{ backgroundColor: 'var(--dl-accent)', color: 'var(--dl-accent-fg)' }}
                    >
                      {runningSim ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
                      模拟脱敏预览
                    </button>
                  </div>
                  <textarea
                    rows={2}
                    value={simText}
                    onChange={(e) => setSimText(e.target.value)}
                    className={`${inputCls} !text-[13px]`}
                  />
                  {simResult && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[12.5px]">
                      <div
                        className="rounded-xl p-3 border space-y-1"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                      >
                        <div className="font-semibold" style={{ color: 'var(--dl-text)' }}>
                          {simResult.blocked
                            ? '已触发纯本地硬隔离拦截（0 字节外发）'
                            : `发往云端模型的伪装文本（隐藏 ${simResult.total_masked} 处）`}
                        </div>
                        <div className="font-mono whitespace-pre-wrap break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                          {simResult.blocked ? 'BLOCKED BY LOCAL-ONLY FIREWALL' : simResult.sanitized_text}
                        </div>
                      </div>
                      <div
                        className="rounded-xl p-3 border space-y-1"
                        style={{ backgroundColor: 'var(--dl-subtle)', borderColor: 'var(--dl-border)' }}
                      >
                        <div className="font-semibold text-emerald-700 dark:text-emerald-300">
                          模型返回后的本地无损还原效果
                        </div>
                        <div className="whitespace-pre-wrap break-words" style={{ color: 'var(--dl-text-secondary)' }}>
                          {simResult.blocked ? '请切换本地 Ollama/vLLM 模型执行。' : simResult.restored_text}
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                {/* Recent Outbound Audit Log */}
                {audits.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[13px] font-medium" style={{ color: 'var(--dl-text-secondary)' }}>
                      最近本地外发脱敏审计（仅存内存，不上传）
                    </div>
                    <div className="max-h-32 overflow-y-auto space-y-1">
                      {audits.slice(0, 8).map((a, idx) => (
                        <div
                          key={`${a.ts}-${idx}`}
                          className="flex items-center justify-between gap-2 rounded-xl px-3 py-1.5 text-[12px] border"
                          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)' }}
                        >
                          <span className="font-mono truncate" style={{ color: 'var(--dl-text)' }}>
                            {a.model || a.target_host} ({a.target_host})
                          </span>
                          <span style={{ color: a.blocked ? '#e11d48' : 'var(--dl-text-secondary)' }}>
                            {a.blocked
                              ? '已拦截'
                              : a.is_local
                                ? '本机直连'
                                : `已脱敏 ${a.total_masked} 处`}
                          </span>
                        </div>
                      ))}
                    </div>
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
                    className="rounded-xl border p-4 space-y-2.5"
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

            {tab === 'usage' && (
              <ToolModelUsagePanel
                toolModel={toolModel}
                onChangeToolModel={setToolModel}
                modelPool={modelPool}
                primaryModel={model}
                onFeedback={setFeedback}
              />
            )}

            {tab === 'mcp' && <McpServersPanel onFeedback={setFeedback} />}

            {tab === 'secrets' && <SecretsVaultPanel onFeedback={setFeedback} />}

            {tab === 'hooks' && <LifecycleHooksPanel onFeedback={setFeedback} />}

            {tab === 'shortcuts' && (
              <div className="space-y-5">
                {[
                  {
                    title: '全局导航与搜索',
                    rows: [
                      ['Ctrl + K', '打开全局命令面板（跳转会话、看板、切换主题与设置）'],
                      ['Ctrl + ,', '快速打开 / 关闭设置中心'],
                      ['Ctrl + B', '收起 / 展开左侧导航栏'],
                      ['Ctrl + Shift + A', '切换侧边栏模式：科研工作台 ↔ 多智能体调度台'],
                    ],
                  },
                  {
                    title: '科研 Harness 并发与上下文',
                    rows: [
                      ['@', '在输入框中唤起科研对象引用（知识卡 / 文件 / 论文 / 图件 / CLI / 技能）'],
                      ['/', '在输入框中唤起快捷科研命令（/brainstorm /search /analyze /compact）'],
                      ['Ctrl + S', '在输入框聚焦时一键暂存 / 取回草稿'],
                      ['Ctrl + Alt + S', '打开 / 关闭右侧旁白追问抽屉，不污染主线程'],
                    ],
                  },
                  {
                    title: '分屏产物、变更与终端',
                    rows: [
                      ['Ctrl + Alt + B', '切换右侧科学分屏与 3D 预览工作台'],
                      ['Ctrl + D', '快速查看工作区文件变更与 Git Diff'],
                      ['Ctrl + J', '快速打开 / 隐藏内置 xterm 科研终端'],
                      ['Ctrl + Shift + S', '将当前空闲会话标记为完成并切到下一条待办'],
                    ],
                  },
                ].map((grp) => (
                  <div
                    key={grp.title}
                    className="rounded-xl border overflow-hidden"
                    style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
                  >
                    <div
                      className="px-4 py-2.5 text-[13px] font-semibold border-b"
                      style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-subtle)', color: 'var(--dl-text)' }}
                    >
                      {grp.title}
                    </div>
                    <div className="divide-y" style={{ borderColor: 'var(--dl-border)' }}>
                      {grp.rows.map(([keys, desc]) => (
                        <div key={keys} className="px-4 py-2.5 flex items-center justify-between gap-4 text-[13.5px]">
                          <span style={{ color: 'var(--dl-text-secondary)' }}>{desc}</span>
                          <kbd
                            className="px-2.5 py-1 rounded-lg border font-mono text-[12px] shrink-0"
                            style={{
                              borderColor: 'var(--dl-border-strong)',
                              backgroundColor: 'var(--dl-subtle)',
                              color: 'var(--dl-text)',
                            }}
                          >
                            {keys}
                          </kbd>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}

              </div>
            </div>

            {/* Always-Visible Feedback Banner (pinned above footer so test/probe feedback is never scrolled off-screen) */}
            {feedback && (
              <div
                className={`mx-6 my-2.5 rounded-xl border px-4 py-2.5 text-[13.5px] flex items-center gap-2 shrink-0 dl-pop-in ${
                  feedback.ok
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                    : 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300'
                }`}
              >
                {feedback.ok && <CheckCircle2 className="h-4 w-4 shrink-0" />}
                <span className="flex-1 break-words">{feedback.text}</span>
                <button type="button" onClick={() => setFeedback(null)} className="opacity-70 hover:opacity-100">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {/* Footer */}
            <div
              className="flex items-center justify-between gap-2.5 px-6 py-3.5 border-t shrink-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                外观与配色实时预览生效，模型 / CLI / 隐私配置点击右侧保存
              </span>
              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={onClose}
                  className="dl-interactive rounded-xl border px-4 py-2 text-[13.5px] hover:bg-[var(--dl-hover)]"
                  style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
                >
                  关闭
                </button>
                <button
                  type="button"
                  onClick={handleSave}
                  disabled={saving}
                  className="dl-interactive dl-btn-primary rounded-xl px-5 py-2 text-[13.5px] font-medium hover:opacity-90 disabled:opacity-50"
                >
                  {saving ? '保存中…' : '保存设置'}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
