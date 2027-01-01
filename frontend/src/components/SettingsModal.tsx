import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Check,
  ChevronDown,
  ChevronRight,
  Cpu,
  FolderOpen,
  Image as ImageIcon,
  KeyRound,
  Loader2,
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
  ShieldCheck,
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
import { CommercialWorkspaceSection } from './CommercialPanels';
import {
  Badge,
  EmptyState,
  IconButton,
  SegmentedControl,
  SettingsGroup,
  SettingsRow,
  StatusBanner,
  ToggleSwitch,
} from './ui';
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

const PRIVACY_MODE_DESC: Record<PrivacyMode, string> = {
  shield: '自动将保密词、路径与生物序列替换为中性占位符，云端返回后在本机无损还原。',
  local_only: '最高密级：硬拦截一切外部云端模型请求，仅允许本机 Ollama / vLLM。',
  off: '关闭脱敏改写，仅适合完全公开的文献检索与通用代码任务。',
};

const SAVABLE_TABS = new Set<SettingsTab>(['chat', 'pool', 'cli', 'privacy', 'image', 'workspace', 'usage']);

interface QuickVendorChip {
  id: string;
  label: string;
  providerType: 'openai' | 'anthropic';
  baseUrl: string;
  model: string;
}

const PRIMARY_VENDOR_CHIPS: QuickVendorChip[] = [
  { id: 'deepseek', label: 'DeepSeek', providerType: 'openai', baseUrl: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  { id: 'openai', label: 'OpenAI', providerType: 'openai', baseUrl: 'https://api.openai.com/v1', model: 'gpt-4o' },
  { id: 'anthropic', label: 'Anthropic', providerType: 'anthropic', baseUrl: 'https://api.anthropic.com', model: 'claude-sonnet-4-20250514' },
  { id: 'gemini', label: 'Gemini', providerType: 'openai', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/', model: 'gemini-2.5-pro' },
  { id: 'ollama', label: 'Ollama 本地', providerType: 'openai', baseUrl: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b' },
];

// Round 1: default settings surface is 4 core tabs; the rest stay behind the labs toggle.
function normalizeSettingsTab(tab: SettingsTab, labsEnabled: boolean): SettingsTab {
  if (tab === 'shortcuts') return 'workspace';
  if (labsEnabled) return tab;
  if (tab === 'pool' || tab === 'cli' || tab === 'chat') return 'chat';
  if (tab === 'workspace') return 'workspace';
  if (tab === 'privacy' || tab === 'secrets') return 'privacy';
  return 'appearance';
}

const SHORTCUT_GROUPS: Array<{ title: string; rows: [string, string][] }> = [
  {
    title: '全局导航与搜索',
    rows: [
      ['Ctrl + K', '打开全局命令面板（跳转会话、工作区、切换主题与设置）'],
      ['Ctrl + ,', '快速打开 / 关闭设置中心'],
      ['Ctrl + B', '收起 / 展开左侧导航栏'],
      ['Ctrl + Shift + A', '切换侧边栏模式：科研工作台 ↔ 多智能体调度台（需开启实验室功能）'],
    ],
  },
  {
    title: '并发与上下文',
    rows: [
      ['@', '在输入框中唤起科研对象引用'],
      ['/', '在输入框中唤起快捷科研命令'],
      ['Ctrl + S', '在输入框聚焦时暂存 / 取回草稿'],
      ['Ctrl + Alt + S', '打开 / 关闭右侧旁白追问抽屉'],
    ],
  },
  {
    title: '分屏产物、变更与终端',
    rows: [
      ['Ctrl + Alt + B', '切换右侧科学分屏与 3D 预览工作台'],
      ['Ctrl + D', '快速查看工作区文件变更与 Git Diff'],
      ['Ctrl + J', '快速打开 / 隐藏内置终端'],
      ['Ctrl + Shift + S', '标记当前空闲会话为完成并切换下一条'],
    ],
  },
];

interface EditableModelProfile extends ModelProfileInput {
  has_api_key?: boolean;
  api_key_preview?: string;
}

interface Props {
  open: boolean;
  initialTab?: SettingsTab;
  labsEnabled?: boolean;
  onLabsChange?: (enabled: boolean) => void;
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

const fieldCls =
  'h-[32px] w-full rounded-lg border px-2.5 text-[13px] outline-none dl-interactive bg-[var(--dl-subtle)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)]';

const textareaCls =
  'w-full rounded-lg border px-3 py-2 text-[13px] outline-none dl-interactive bg-[var(--dl-subtle)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)]';

export const SettingsModal: React.FC<Props> = ({
  open,
  initialTab = 'appearance',
  labsEnabled = false,
  onLabsChange,
  appVersion = '1.1.0',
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
  // Sub-section inside the unified "模型配置" tab when the labs toggle is off
  const [modelSection, setModelSection] = useState<'primary' | 'pool' | 'cli'>('primary');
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
  const [expandedCliIds, setExpandedCliIds] = useState<Record<string, boolean>>({});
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
  const [highlightedSettingTitle, setHighlightedSettingTitle] = useState<string | null>(null);
  const highlightTimerRef = useRef<number | null>(null);
  const [rendered, setRendered] = useState(open);
  const [closing, setClosing] = useState(false);
  const [cliBaselineJson, setCliBaselineJson] = useState('[]');
  const [pendingNavAction, setPendingNavAction] = useState<
    { type: 'close' } | { type: 'tab'; nextTab: SettingsTab } | null
  >(null);
  const navSearchRef = useRef<HTMLInputElement>(null);
  const contentScrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    return () => {
      if (highlightTimerRef.current) window.clearTimeout(highlightTimerRef.current);
    };
  }, []);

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
      contentScrollRef.current.scrollTo({ top: 0, behavior: 'auto' });
    }
  }, [tab]);

  // If the labs toggle is switched off while on an advanced tab, fall back to its core home tab
  useEffect(() => {
    if (labsEnabled) return;
    if (tab === 'pool' || tab === 'cli') setModelSection(tab);
    const normalized = normalizeSettingsTab(tab, false);
    if (normalized !== tab) setTab(normalized);
  }, [labsEnabled, tab]);

  const [loadWarning, setLoadWarning] = useState('');

  useEffect(() => {
    if (open) {
      setTab(normalizeSettingsTab(initialTab, labsEnabled));
      setModelSection(initialTab === 'pool' ? 'pool' : initialTab === 'cli' ? 'cli' : 'primary');
      setFeedback(null);
      setLoadWarning('');
      api
        .listPrivacyAudits(15)
        .then((res) => setAudits(res.audits))
        .catch(() => setLoadWarning('部分审计记录或 CLI 状态读取失败，请稍后重试。'));
      api
        .listCliAgents()
        .then((res) => {
          const mapped: EditableCliAgent[] = res.agents.map((a: CliAgentPublic) => ({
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
          }));
          setCliAgents(mapped);
          setCliBaselineJson(
            JSON.stringify(
              mapped.map((a) => ({
                id: a.id,
                name: a.name,
                executable: a.executable,
                enabled: a.enabled,
                default_model: a.default_model,
                models_text: a.models_text,
                permission_mode: a.permission_mode,
                role_hint: a.role_hint,
                api_key: '',
                api_key_env: a.api_key_env,
                base_url: a.base_url,
                command_template: a.command_template,
                is_local: a.is_local,
              })),
            ),
          );
        })
        .catch(() => setLoadWarning('部分审计记录或 CLI 状态读取失败，请稍后重试。'));
      setPendingNavAction(null);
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

  const readyCliCount = useMemo(() => cliAgents.filter((a) => a.detected && a.enabled).length, [cliAgents]);

  // Unified dirty-state detection across server-persisted settings (excludes instant-apply appearance/labs toggles)
  const formDirty = useMemo(() => {
    if (!config) return false;
    if (
      providerType !== config.chat.provider_type ||
      baseUrl !== config.chat.base_url ||
      apiKey.trim() !== '' ||
      model !== config.chat.model ||
      contextWindow !== config.chat.context_window ||
      maxTurns !== config.chat.max_turns
    ) {
      return true;
    }
    if (
      imgReuse !== config.image.use_chat_credentials ||
      imgBaseUrl !== config.image.base_url ||
      imgApiKey.trim() !== '' ||
      imgModel !== config.image.model ||
      imgSize !== config.image.default_size
    ) {
      return true;
    }
    if (workspaceDir !== (config.default_workspace ?? '')) return true;

    const basePrivacy = { ...DEFAULT_PRIVACY, ...(config.privacy || {}) };
    if (JSON.stringify(privacy) !== JSON.stringify(basePrivacy)) return true;

    const baseTool = { ...DEFAULT_TOOL_MODEL, ...(config.tool_model || {}) };
    if (JSON.stringify(toolModel) !== JSON.stringify(baseTool)) return true;

    const normalizePool = (arr: EditableModelProfile[]) =>
      arr.map((m) => ({
        id: m.id,
        name: m.name,
        vendor: m.vendor,
        provider_type: m.provider_type,
        base_url: m.base_url,
        api_key: (m.api_key || '').trim(),
        model: m.model,
        role_hint: m.role_hint,
        temperature: m.temperature,
        context_window: m.context_window,
        enabled: m.enabled,
        is_local: m.is_local,
      }));
    const basePool = (config.model_pool || []).map((m) => ({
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
    }));
    if (JSON.stringify(normalizePool(modelPool)) !== JSON.stringify(basePool)) return true;

    if (cliAgents.length > 0) {
      const curCliJson = JSON.stringify(
        cliAgents.map((a) => ({
          id: a.id,
          name: a.name,
          executable: a.executable,
          enabled: a.enabled,
          default_model: a.default_model,
          models_text: a.models_text,
          permission_mode: a.permission_mode,
          role_hint: a.role_hint,
          api_key: (a.api_key || '').trim(),
          api_key_env: a.api_key_env,
          base_url: a.base_url,
          command_template: a.command_template,
          is_local: a.is_local,
        })),
      );
      if (curCliJson !== cliBaselineJson) return true;
    }

    return false;
  }, [
    config,
    providerType,
    baseUrl,
    apiKey,
    model,
    contextWindow,
    maxTurns,
    imgReuse,
    imgBaseUrl,
    imgApiKey,
    imgModel,
    imgSize,
    workspaceDir,
    privacy,
    toolModel,
    modelPool,
    cliAgents,
    cliBaselineJson,
  ]);

  const resetFormFromConfig = () => {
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
    try {
      const parsedCli = JSON.parse(cliBaselineJson) as Array<Record<string, unknown>>;
      const byId = new Map(parsedCli.map((x) => [String(x.id || ''), x]));
      setCliAgents((prev) =>
        prev
          .filter((a) => byId.has(a.id))
          .map((a) => {
            const orig = byId.get(a.id)!;
            return {
              ...a,
              name: String(orig.name ?? a.name),
              executable: String(orig.executable ?? a.executable),
              enabled: Boolean(orig.enabled ?? a.enabled),
              default_model: String(orig.default_model ?? a.default_model),
              models_text: String(orig.models_text ?? a.models_text ?? ''),
              permission_mode: (orig.permission_mode as CliPermissionMode) || a.permission_mode,
              role_hint: String(orig.role_hint ?? a.role_hint),
              api_key: '',
              api_key_env: String(orig.api_key_env ?? a.api_key_env),
              base_url: String(orig.base_url ?? a.base_url),
              command_template: String(orig.command_template ?? a.command_template ?? ''),
              is_local: Boolean(orig.is_local ?? a.is_local),
            };
          }),
      );
    } catch {
      // ignore cli reset parse failure
    }
  };

  const requestClose = () => {
    if (formDirty) {
      setPendingNavAction({ type: 'close' });
      return;
    }
    onClose();
  };

  const requestTabChange = (nextTab: SettingsTab) => {
    if (nextTab === tab) return;
    if (formDirty) {
      setPendingNavAction({ type: 'tab', nextTab });
      return;
    }
    setTab(nextTab);
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (pendingNavAction) {
          setPendingNavAction(null);
          return;
        }
        if (navSearch) {
          setNavSearch('');
          return;
        }
        if (formDirty) {
          setPendingNavAction({ type: 'close' });
          return;
        }
        onClose();
      } else if (
        e.key === '/' &&
        document.activeElement?.tagName !== 'INPUT' &&
        document.activeElement?.tagName !== 'TEXTAREA'
      ) {
        e.preventDefault();
        navSearchRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose, navSearch, formDirty, pendingNavAction]);

  const showSaveButton = SAVABLE_TABS.has(tab) || formDirty;

  const navGroups = useMemo(() => {
    const coreItems = [
      {
        id: 'chat' as SettingsTab,
        label: '模型配置',
        subtitle: '主对话模型、多模型池与本机 CLI 工具',
        keywords:
          'openai anthropic api key base url model token ollama llama.cpp 主模型 密钥 接口 多模型池 圆桌 CLI claude codex opencode pi',
        searchItems: [
          '接口协议',
          'API Base URL',
          'API Key',
          '模型 ID',
          '上下文窗口',
          '最大推理轮次',
          '连通性测试',
          'llama.cpp',
          'Ollama',
          '多模型池',
          'CLI 工具',
        ],
        icon: <Plug className="h-4 w-4" />,
        statusDot: !config?.chat.has_api_key,
        kbd: '',
      },
      {
        id: 'workspace' as SettingsTab,
        label: '工作区与环境',
        subtitle: '默认沙箱目录、硬件算力、运行环境与快捷键',
        keywords: 'workspace path folder gpu cpu python hardware shortcut hotkey 工作区 目录 算力 硬件 环境 快捷键',
        searchItems: ['默认沙箱目录', '操作系统', 'Python 版本', '处理器', 'GPU 加速', '命令面板 Ctrl+K', '设置中心 Ctrl+,', '侧边栏 Ctrl+B'],
        icon: <Cpu className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'privacy' as SettingsTab,
        label: '隐私与安全',
        subtitle: '纯本地硬隔离、脱敏护盾、零训练请求头与密钥状态',
        keywords: 'privacy shield mask local pii smiles fasta 隐私 脱敏 防泄露 本地 隔离 审计 密钥 安全',
        searchItems: ['外发隐私策略', '零存储请求头', '自定义保密词库', '脱敏文件路径', '生物序列脱敏', 'SMILES 脱敏', '实时脱敏演练箱', '外发审计', '密钥状态'],
        icon: <ShieldCheck className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'appearance' as SettingsTab,
        label: '外观与偏好',
        subtitle: '明暗模式、主题配色、字号、启动过渡与实验室开关',
        keywords: 'theme light dark color accent font splash labs experimental 主题 配色 浅色 深色 字体 启动 品牌 实验室 高级',
        searchItems: ['明暗外观', '主题预设', '自定义强调色', '画布背景底色', '界面文字大小', '启动过渡画面', '工作台标题', '首页欢迎语', '实验室与高级功能'],
        icon: <Palette className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
    ];

    const advancedItems = [
      {
        id: 'pool' as SettingsTab,
        label: '多模型池',
        subtitle: 'DeepSeek / GPT / Claude / Gemini / Ollama 多模型圆桌讨论',
        keywords: 'pool roundtable deepseek claude gpt gemini ollama 多模型 圆桌 头脑风暴',
        searchItems: ['厂商预设', 'DeepSeek', 'Claude', 'Gemini', 'Ollama', '圆桌研讨角色'],
        icon: <Users className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'cli' as SettingsTab,
        label: 'CLI 工具',
        subtitle: '本机 Claude Code / Codex / OpenCode / Pi 等 CLI 引擎',
        keywords: 'cli claude code codex opencode pi agy bridge worktree 终端 代理 智能体',
        searchItems: ['Claude Code', 'Codex', 'OpenCode', 'Pi Agent', 'Bridge 注入', '执行权限', '自定义 CLI'],
        icon: <Terminal className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'mcp' as SettingsTab,
        label: 'MCP 服务',
        subtitle: '标准 stdio / HTTP·SSE MCP 接入与工具发现',
        keywords: 'mcp server stdio sse jsonrpc tools 工具 协议 扩展',
        searchItems: ['stdio 传输', 'HTTP / SSE', '探测工具', '快捷预设'],
        icon: <Server className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'secrets' as SettingsTab,
        label: '凭据保险箱',
        subtitle: '只写不回显本机加密凭据库，安全注入并防输出泄露',
        keywords: 'secret vault key token password 密钥 保险箱 凭据 加密 脱敏',
        searchItems: ['加密写入', '环境变量注入', '只写不回显', 'SECRET 引用'],
        icon: <KeyRound className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'hooks' as SettingsTab,
        label: '生命周期 Hooks',
        subtitle: '任务与工具执行前后自动触发本机脚本或合规门控',
        keywords: 'hook lifecycle pre_tool post_turn script gate 钩子 脚本 校验 拦截',
        searchItems: ['触发事件', '正则过滤', '门控拦截模式', '钩子试跑'],
        icon: <Webhook className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'usage' as SettingsTab,
        label: '分流与用量',
        subtitle: '轻量 Tool Model 成本分流与本机 Token / 费用仪表盘',
        keywords: 'usage token cost tool model budget 费用 用量 分流 统计 成本',
        searchItems: ['轻量成本分流', '专用模型', 'Token 统计', '估算费用', '模型分布'],
        icon: <Activity className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
      {
        id: 'image' as SettingsTab,
        label: '科研生图',
        subtitle: '学术机制图与配图生成模型参数配置',
        keywords: 'image figure flux gpt-image 生图 绘图 机制图 svg',
        searchItems: ['复用对话凭证', '生图 Base URL', '图像模型 ID', '默认出图比例'],
        icon: <ImageIcon className="h-4 w-4" />,
        statusDot: false,
        kbd: '',
      },
    ];

    const groups: Array<{ group: string; items: typeof coreItems }> = [
      { group: '常用设置', items: coreItems },
    ];
    if (labsEnabled) {
      groups.push({ group: '高级与集成', items: advancedItems });
    }
    return groups;
  }, [config?.chat.has_api_key, labsEnabled]);

  const filteredNavGroups = useMemo(() => {
    const q = navSearch.trim().toLowerCase();
    if (!q) {
      return navGroups.map((g) => ({
        ...g,
        items: g.items.map((it) => ({ ...it, matchedHints: [] as string[] })),
      }));
    }
    return navGroups
      .map((g) => ({
        ...g,
        items: g.items
          .map((it) => {
            const matchedHints = it.searchItems.filter((s) => s.toLowerCase().includes(q));
            const hay = `${it.label} ${it.subtitle} ${it.keywords} ${it.searchItems.join(' ')}`.toLowerCase();
            return hay.includes(q) ? { ...it, matchedHints } : null;
          })
          .filter((x): x is NonNullable<typeof x> => x !== null),
      }))
      .filter((g) => g.items.length > 0);
  }, [navGroups, navSearch]);

  const settingsSearchResults = useMemo(() => {
    const q = navSearch.trim().toLowerCase();
    if (!q) return [];
    const results: Array<{ tab: SettingsTab; category: string; title: string; detail: string }> = [];
    const seen = new Set<string>();
    for (const group of navGroups) {
      for (const item of group.items) {
        const hitItems = item.searchItems.filter((entry) => entry.toLowerCase().includes(q));
        for (const title of hitItems) {
          const key = `${item.id}:${title}`;
          if (seen.has(key)) continue;
          seen.add(key);
          results.push({ tab: item.id, category: item.label, title, detail: item.subtitle });
        }
        const metaMatches = `${item.label} ${item.subtitle} ${item.keywords}`.toLowerCase().includes(q);
        if (metaMatches && hitItems.length === 0) {
          const key = `${item.id}:__tab__`;
          if (!seen.has(key)) {
            seen.add(key);
            results.push({ tab: item.id, category: item.label, title: item.label, detail: item.subtitle });
          }
        }
      }
    }
    return results.slice(0, 36);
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

  const activePaperSurface: 'warm' | 'pure' | 'dark' = useMemo(() => {
    if (themeMode === 'dark') return 'dark';
    if (themeMode === 'light' && appearance.surface_tint === 'warm') return 'warm';
    if (typeof document !== 'undefined' && document.documentElement.dataset.paperSurface === 'warm' && !document.documentElement.classList.contains('dark')) {
      return 'warm';
    }
    return 'pure';
  }, [themeMode, appearance.surface_tint]);

  const applyPaperSurface = (surface: 'warm' | 'pure' | 'dark') => {
    try {
      if (surface === 'dark') {
        document.documentElement.classList.add('dark');
        onAppearanceChange('dark', appearance);
        return;
      }
      localStorage.setItem('probelab-paper-surface-v1', surface);
      document.documentElement.dataset.paperSurface = surface;
      document.documentElement.classList.remove('dark');
    } catch {
      // ignore storage failures
    }
    const isDarkPreset = appearance.preset === 'obsidian' || appearance.preset === 'soft-dark';
    onAppearanceChange('light', {
      ...appearance,
      surface_tint: surface === 'warm' ? 'warm' : 'pure',
      preset: isDarkPreset ? (surface === 'warm' ? 'warm' : 'percho') : appearance.preset,
    });
  };

  const jumpToSearchResult = (targetTab: SettingsTab, title: string) => {
    setTab(targetTab);
    setNavSearch('');
    setHighlightedSettingTitle(title);
    if (highlightTimerRef.current) window.clearTimeout(highlightTimerRef.current);
    window.setTimeout(() => {
      const container = contentScrollRef.current;
      if (!container) return;
      const needle = title.trim().toLowerCase();
      const rows = Array.from(container.querySelectorAll<HTMLElement>('[data-settings-row="true"]'));
      const matchedRow =
        rows.find((row) => {
          const heading = row.querySelector('label, span');
          const txt = (heading?.textContent || '').trim().toLowerCase();
          return txt === needle || txt.includes(needle) || needle.includes(txt);
        }) ||
        Array.from(container.querySelectorAll<HTMLElement>('h2,h3,label')).find((el) =>
          (el.textContent || '').trim().toLowerCase().includes(needle),
        );
      matchedRow?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }, 90);
    highlightTimerRef.current = window.setTimeout(() => setHighlightedSettingTitle(null), 1800);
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

  const toggleCliExpand = (id: string) => {
    setExpandedCliIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const addCustomCliAgent = () => {
    const suffix = Math.random().toString(36).slice(2, 6);
    const id = `custom_${suffix}`;
    setCliAgents((prev) => [
      ...prev,
      {
        id,
        name: '自定义 CLI Agent',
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
    setExpandedCliIds((prev) => ({ ...prev, [id]: true }));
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

  const handleSave = async (): Promise<boolean> => {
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
      if (cliAgents.length > 0) {
        setCliAgents((prev) => prev.map((a) => ({ ...a, api_key: '' })));
        setCliBaselineJson(
          JSON.stringify(
            cliAgents.map((a) => ({
              id: a.id,
              name: a.name,
              executable: a.executable,
              enabled: a.enabled,
              default_model: a.default_model,
              models_text: a.models_text,
              permission_mode: a.permission_mode,
              role_hint: a.role_hint,
              api_key: '',
              api_key_env: a.api_key_env,
              base_url: a.base_url,
              command_template: a.command_template,
              is_local: a.is_local,
            })),
          ),
        );
      }
      setFeedback({ ok: true, text: '设置已保存生效。' });
      return true;
    } catch (e: any) {
      setFeedback({ ok: false, text: e.message || '保存失败' });
      return false;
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

  const renderKeyCombo = (combo: string) => {
    const parts = combo.split('+').map((s) => s.trim()).filter(Boolean);
    return (
      <span className="inline-flex items-center gap-1 shrink-0">
        {parts.map((part, idx) => (
          <React.Fragment key={`${part}-${idx}`}>
            {idx > 0 && (
              <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                +
              </span>
            )}
            <kbd className="dl-kbd">{part}</kbd>
          </React.Fragment>
        ))}
      </span>
    );
  };

  const renderShortcuts = () => (
    <>
      {SHORTCUT_GROUPS.map((grp) => (
        <SettingsGroup key={grp.title} title={grp.title}>
          {grp.rows.map(([keys, desc]) => (
            <SettingsRow
              key={keys}
              title={<span className="font-normal text-[13px]">{desc}</span>}
              control={renderKeyCombo(keys)}
            />
          ))}
        </SettingsGroup>
      ))}
    </>
  );

  return (
    <div
      className={`fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-3 sm:p-5 ${
        closing ? 'dl-overlay-out' : 'dl-overlay-in'
      }`}
      onClick={requestClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="ProbeLab 设置中心"
        onClick={(e) => e.stopPropagation()}
        className={`dl-popover w-[min(1000px,94vw)] h-[min(760px,88vh)] rounded-xl overflow-hidden flex flex-col ${
          closing ? 'dl-sheet-out' : 'dl-sheet-in'
        }`}
      >
        <div className="flex-1 min-h-0 flex flex-col sm:flex-row">
          {/* Left Navigation Rail */}
          <aside
            className="sm:w-[216px] shrink-0 flex flex-col border-b sm:border-b-0 sm:border-r select-none"
            style={{ borderColor: 'var(--dl-border)', background: 'var(--dl-sidebar)' }}
          >
            <div className="px-4 pt-3.5 pb-2.5">
              <div className="text-[14.5px] font-semibold tracking-[-0.01em]" style={{ color: 'var(--dl-text)' }}>
                设置中心
              </div>
              <div
                data-testid="settings-app-version"
                className="text-[11.5px] font-mono dl-tabular mt-0.5"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                ProbeLab v{appVersion}
              </div>
            </div>

            {/* Instant Search */}
            <div className="px-3 pb-2.5">
              <div
                className="flex items-center gap-2 rounded-full border h-[30px] px-3 dl-interactive focus-within:border-[var(--dl-border-strong)]"
                style={{ backgroundColor: 'var(--dl-card)', borderColor: 'var(--dl-border)' }}
              >
                <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text-muted)' }} />
                <input
                  ref={navSearchRef}
                  type="text"
                  value={navSearch}
                  onChange={(e) => setNavSearch(e.target.value)}
                  placeholder="搜索"
                  aria-label="搜索设置"
                  className="dl-input-bare flex-1 min-w-0 bg-transparent text-[12.5px] outline-none"
                  style={{ color: 'var(--dl-text)' }}
                />
                {navSearch && (
                  <button
                    type="button"
                    aria-label="清空搜索"
                    onClick={() => setNavSearch('')}
                    className="opacity-65 hover:opacity-100"
                    style={{ color: 'var(--dl-text-muted)' }}
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
            </div>

            <nav className="flex-1 overflow-y-auto px-2 pb-3 space-y-3.5">
              {filteredNavGroups.length === 0 ? (
                <div className="px-3 py-6 text-center text-[12.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                  未找到匹配的设置项
                </div>
              ) : (
                filteredNavGroups.map((grp) => (
                  <div key={grp.group} className="space-y-0.5">
                    <div
                      className="px-2.5 pb-1 text-[11.5px] font-medium"
                      style={{ color: 'var(--dl-text-muted)' }}
                    >
                      {grp.group}
                    </div>
                    {grp.items.map((item) => {
                      const active = tab === item.id;
                      const showHints = Boolean(navSearch.trim()) && item.matchedHints.length > 0;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          data-testid={`settings-tab-${item.id}`}
                          onClick={() => requestTabChange(item.id)}
                          className={`dl-interactive w-full flex flex-col justify-center px-2.5 rounded-lg text-[13px] text-left hover:bg-[var(--dl-hover)] ${
                            showHints ? 'py-1.5' : 'h-[32px] whitespace-nowrap'
                          }`}
                          style={{
                            backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                            color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                            fontWeight: active ? 500 : 400,
                          }}
                        >
                          <span className="w-full flex items-center justify-between gap-2">
                            <span className="flex items-center gap-2 min-w-0">
                              <span
                                className="shrink-0"
                                style={{ color: active ? 'var(--dl-text)' : 'var(--dl-text-muted)' }}
                              >
                                {item.icon}
                              </span>
                              <span className="truncate">{item.label}</span>
                            </span>
                            {item.statusDot && (
                              <span
                                aria-hidden="true"
                                title="待配置"
                                className="h-[6px] w-[6px] rounded-full shrink-0"
                                style={{ backgroundColor: 'var(--dl-status-warn)' }}
                              />
                            )}
                            {item.kbd && <kbd className="dl-kbd shrink-0">{item.kbd}</kbd>}
                          </span>
                          {showHints && (
                            <span
                              className="pl-6 mt-0.5 text-[11.5px] font-normal truncate w-full"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              匹配：{item.matchedHints.slice(0, 3).join('、')}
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

          {/* Right Settings Content */}
          <div className="flex-1 min-w-0 flex flex-col" style={{ backgroundColor: 'var(--dl-bg)' }}>
            {/* Header */}
            <div
              className="flex items-center justify-between gap-3 px-6 py-3.5 border-b shrink-0"
              style={{ borderColor: 'var(--dl-border)' }}
            >
              <div className="min-w-0">
                <div
                  className="flex items-center gap-2 text-[15px] font-semibold tracking-[-0.01em]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  <span style={{ color: 'var(--dl-text-secondary)' }}>设置</span>
                  <span style={{ color: 'var(--dl-text-muted)' }}>/</span>
                  <span style={{ color: 'var(--dl-text-secondary)' }}>{activeNavMeta.icon}</span>
                  <span>{activeNavMeta.label}</span>
                </div>
                <p className="text-[12px] mt-0.5 truncate" style={{ color: 'var(--dl-text-muted)' }}>
                  {activeNavMeta.subtitle}
                </p>
              </div>
              <IconButton
                size="md"
                label="关闭设置"
                icon={<X className="h-4 w-4" />}
                onClick={requestClose}
              />
            </div>

            {/* Scrollable Body */}
            <div ref={contentScrollRef} className="flex-1 overflow-y-auto px-6 pt-5 pb-12 scroll-pb-12">
              <div key={tab} className="dl-tab-swap max-w-[880px] mx-auto space-y-5">
                {loadWarning && (
                  <StatusBanner
                    appearance="inline"
                    variant="warning"
                    onDismiss={() => setLoadWarning('')}
                  >
                    {loadWarning}
                  </StatusBanner>
                )}

                {navSearch.trim() && (
                  <SettingsGroup
                    title="跨分类搜索结果"
                    note={`${settingsSearchResults.length} 项`}
                  >
                    {settingsSearchResults.length ? (
                      settingsSearchResults.map((result, index) => (
                        <button
                          key={`${result.tab}-${result.title}-${index}`}
                          type="button"
                          onClick={() => jumpToSearchResult(result.tab, result.title)}
                          className="dl-interactive w-full flex items-center justify-between gap-3 px-[15px] py-2.5 text-left hover:bg-[var(--dl-hover)]"
                        >
                          <span className="min-w-0 flex-1">
                            <span
                              className="block text-[13.5px] font-medium truncate"
                              style={{ color: 'var(--dl-text)' }}
                            >
                              {result.title}
                            </span>
                            <span
                              className="block truncate text-[12px]"
                              style={{ color: 'var(--dl-text-muted)' }}
                            >
                              {result.detail}
                            </span>
                          </span>
                          <span
                            className="shrink-0 rounded-md border px-2 py-0.5 text-[11.5px]"
                            style={{
                              borderColor: 'var(--dl-border)',
                              backgroundColor: 'var(--dl-sidebar)',
                              color: 'var(--dl-text-secondary)',
                            }}
                          >
                            {result.category}
                          </span>
                        </button>
                      ))
                    ) : (
                      <div
                        className="px-[15px] py-4 text-[12.5px]"
                        style={{ color: 'var(--dl-text-muted)' }}
                      >
                        没有匹配的设置项，请尝试其他关键词。
                      </div>
                    )}
                  </SettingsGroup>
                )}

                {tab === 'appearance' && (
                  <div className="space-y-5 pb-6">
                    <SettingsGroup title="外观与配色">
                      <SettingsRow
                        title="界面材质 / 主题预设"
                        description="切换阅读画布材质，同步兼容明暗外观偏好"
                        highlighted={Boolean(highlightedSettingTitle && '界面材质 / 主题预设'.includes(highlightedSettingTitle))}
                        onReset={
                          activePaperSurface !== 'pure'
                            ? () => applyPaperSurface('pure')
                            : undefined
                        }
                        resetLabel="重置界面材质为纯白科研"
                        control={
                          <div
                            role="radiogroup"
                            aria-label="界面材质 / 主题预设"
                            className="grid grid-cols-3 gap-1.5"
                          >
                            {(
                              [
                                { value: 'warm', label: '暖纸书房', bg: '#faf8f2', rail: '#f0ebe0', border: '#e2dccc' },
                                { value: 'pure', label: '纯白科研', bg: '#ffffff', rail: '#f4f4f6', border: '#dcdce2' },
                                { value: 'dark', label: '深曜夜间', bg: '#1a1a1e', rail: '#26262b', border: '#383840' },
                              ] as const
                            ).map((opt) => {
                              const active = activePaperSurface === opt.value;
                              return (
                                <button
                                  key={opt.value}
                                  type="button"
                                  role="radio"
                                  aria-checked={active}
                                  onClick={() => applyPaperSurface(opt.value)}
                                  className="dl-interactive inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[12px] whitespace-nowrap"
                                  style={{
                                    borderColor: active ? 'var(--dl-accent)' : 'var(--dl-border)',
                                    backgroundColor: active ? 'var(--dl-sel)' : 'var(--dl-card)',
                                    color: active ? 'var(--dl-text)' : 'var(--dl-text-secondary)',
                                    fontWeight: active ? 500 : 400,
                                  }}
                                >
                                  <span
                                    aria-hidden="true"
                                    className="inline-flex h-3.5 w-4 rounded-[3px] overflow-hidden border shrink-0"
                                    style={{ borderColor: opt.border }}
                                  >
                                    <span className="w-[40%] h-full" style={{ backgroundColor: opt.rail }} />
                                    <span className="w-[60%] h-full" style={{ backgroundColor: opt.bg }} />
                                  </span>
                                  <span>{opt.label}</span>
                                </button>
                              );
                            })}
                          </div>
                        }
                      />
                      <SettingsRow
                        title="明暗外观"
                        description="更改后即时生效"
                        control={
                          <SegmentedControl
                            mode="radiogroup"
                            size="sm"
                            ariaLabel="明暗外观"
                            value={themeMode}
                            onChange={(v) => onAppearanceChange(v as ThemeMode, appearance)}
                            options={[
                              { value: 'light', label: '浅色', icon: <Sun className="h-3.5 w-3.5" /> },
                              { value: 'dark', label: '深色', icon: <Moon className="h-3.5 w-3.5" /> },
                              { value: 'system', label: '跟随系统', icon: <Monitor className="h-3.5 w-3.5" /> },
                            ]}
                          />
                        }
                      />
                      <SettingsRow
                        title="主题预设"
                        description="点击快速切换整套底色与强调色"
                        below={
                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 pt-0.5">
                            {THEME_PRESETS.map((p) => {
                              const active = appearance.preset === p.id;
                              return (
                                <button
                                  key={p.id}
                                  type="button"
                                  title={p.desc}
                                  onClick={() => applyPreset(p.id)}
                                  className="dl-interactive flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left hover:bg-[var(--dl-hover)]"
                                  style={{
                                    backgroundColor: active ? 'var(--dl-sel)' : 'transparent',
                                    borderColor: active ? 'var(--dl-border-strong)' : 'var(--dl-border-soft)',
                                    color: 'var(--dl-text)',
                                  }}
                                >
                                  <span className="flex items-center gap-2 min-w-0">
                                    <span className="flex items-center -space-x-1 shrink-0">
                                      {p.swatches.map((hex, idx) => (
                                        <span
                                          key={idx}
                                          className="h-3.5 w-3.5 rounded-full border border-black/15"
                                          style={{ backgroundColor: hex }}
                                        />
                                      ))}
                                    </span>
                                    <span className="text-[12.5px] font-medium truncate">{p.name}</span>
                                  </span>
                                  {active && (
                                    <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--dl-text)' }} />
                                  )}
                                </button>
                              );
                            })}
                            <button
                              type="button"
                              onClick={() => onAppearanceChange('light', { ...DEFAULT_APPEARANCE })}
                              className="dl-interactive flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-2 text-[12.5px] hover:bg-[var(--dl-hover)]"
                              style={{
                                borderColor: 'var(--dl-border-soft)',
                                color: 'var(--dl-text-secondary)',
                              }}
                            >
                              <RotateCcw className="h-3.5 w-3.5 shrink-0" />
                              <span className="truncate">恢复默认</span>
                            </button>
                          </div>
                        }
                      />
                      <SettingsRow
                        title="自定义强调色"
                        description={
                          <span className="font-mono dl-tabular">{appearance.accent_color.toUpperCase()}</span>
                        }
                        control={
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            {ACCENT_SWATCHES.map((sw) => {
                              const active = appearance.accent_color.toLowerCase() === sw.color.toLowerCase();
                              return (
                                <button
                                  key={sw.color}
                                  type="button"
                                  title={sw.label}
                                  aria-label={`强调色：${sw.label}`}
                                  onClick={() => updateAppearance({ accent_color: sw.color, preset: 'custom' })}
                                  className="h-6 w-6 rounded-full flex items-center justify-center border border-black/15 dark:border-white/20"
                                  style={{
                                    backgroundColor: sw.color,
                                    boxShadow: active ? `0 0 0 2px var(--dl-card), 0 0 0 3.5px ${sw.color}` : undefined,
                                  }}
                                >
                                  {active && <Check className="h-3 w-3 text-white" />}
                                </button>
                              );
                            })}
                            <label
                              className="dl-btn dl-btn-sm dl-btn-outline cursor-pointer ml-1"
                              title="打开系统调色盘"
                            >
                              <input
                                type="color"
                                value={appearance.accent_color}
                                onChange={(e) => updateAppearance({ accent_color: e.target.value, preset: 'custom' })}
                                className="h-3.5 w-3.5 rounded cursor-pointer border-0 bg-transparent p-0"
                              />
                              <span>自选</span>
                            </label>
                          </div>
                        }
                      />
                      <SettingsRow
                        title="画布背景底色"
                        description="调整阅读区域底色倾向"
                        control={
                          <div className="flex items-center gap-2">
                            <SegmentedControl
                              mode="radiogroup"
                              size="sm"
                              ariaLabel="画布背景底色"
                              value={appearance.surface_tint}
                              onChange={(v) =>
                                updateAppearance({
                                  surface_tint: v as AppearanceSettings['surface_tint'],
                                  preset: 'custom',
                                })
                              }
                              options={[
                                { value: 'pure', label: '纯净' },
                                { value: 'soft', label: '微灰' },
                                { value: 'warm', label: '暖白' },
                                { value: 'custom', label: '自定义' },
                              ]}
                            />
                            {appearance.surface_tint === 'custom' && (
                              <label
                                className="inline-flex items-center gap-1.5 rounded-md border h-[28px] px-2 text-[12px] cursor-pointer"
                                style={{ borderColor: 'var(--dl-border)' }}
                              >
                                <input
                                  type="color"
                                  value={appearance.custom_bg || '#ffffff'}
                                  onChange={(e) =>
                                    updateAppearance({
                                      custom_bg: e.target.value,
                                      surface_tint: 'custom',
                                      preset: 'custom',
                                    })
                                  }
                                  className="h-4 w-4 border-0 bg-transparent p-0 cursor-pointer"
                                />
                                <span className="font-mono dl-tabular text-[11.5px]">
                                  {(appearance.custom_bg || '#ffffff').toUpperCase()}
                                </span>
                              </label>
                            )}
                          </div>
                        }
                      />
                    </SettingsGroup>

                    <SettingsGroup title="排版与启动">
                      <SettingsRow
                        title="界面文字大小"
                        description="全局基础字号缩放"
                        highlighted={Boolean(highlightedSettingTitle && '界面文字大小'.includes(highlightedSettingTitle))}
                        onReset={
                          appearance.font_scale !== 'normal'
                            ? () => updateAppearance({ font_scale: 'normal' })
                            : undefined
                        }
                        control={
                          <SegmentedControl
                            mode="radiogroup"
                            size="sm"
                            ariaLabel="界面文字大小"
                            value={appearance.font_scale}
                            onChange={(v) =>
                              updateAppearance({ font_scale: v as AppearanceSettings['font_scale'] })
                            }
                            options={[
                              { value: 'compact', label: '紧凑' },
                              { value: 'normal', label: '标准' },
                              { value: 'comfortable', label: '舒展' },
                            ]}
                          />
                        }
                      />
                      <SettingsRow
                        title="启动过渡画面"
                        description="默认关闭；开启后启动时显示简洁淡入标题"
                        control={
                          <div className="flex items-center gap-2.5">
                            <button
                              type="button"
                              onClick={onReplaySplash}
                              className="dl-btn dl-btn-sm dl-btn-outline"
                            >
                              <Play className="h-3 w-3" />
                              <span>预览</span>
                            </button>
                            <ToggleSwitch
                              checked={appearance.splash_enabled}
                              onChange={(checked) => updateAppearance({ splash_enabled: checked })}
                              ariaLabel="启用启动过渡画面"
                            />
                          </div>
                        }
                      />
                    </SettingsGroup>

                    <SettingsGroup title="品牌与欢迎语">
                      <SettingsRow
                        title="工作台标题"
                        highlighted={Boolean(highlightedSettingTitle && '工作台标题'.includes(highlightedSettingTitle))}
                        onReset={
                          appearance.brand_name !== DEFAULT_APPEARANCE.brand_name
                            ? () => updateAppearance({ brand_name: DEFAULT_APPEARANCE.brand_name })
                            : undefined
                        }
                        control={
                          <input
                            value={appearance.brand_name}
                            onChange={(e) => updateAppearance({ brand_name: e.target.value })}
                            placeholder="ProbeLab"
                            className={`${fieldCls} w-[200px] sm:w-[240px]`}
                          />
                        }
                      />
                      <SettingsRow
                        title="首页欢迎语"
                        highlighted={Boolean(highlightedSettingTitle && '首页欢迎语'.includes(highlightedSettingTitle))}
                        onReset={
                          appearance.hero_slogan !== DEFAULT_APPEARANCE.hero_slogan
                            ? () => updateAppearance({ hero_slogan: DEFAULT_APPEARANCE.hero_slogan })
                            : undefined
                        }
                        control={
                          <input
                            value={appearance.hero_slogan}
                            onChange={(e) => updateAppearance({ hero_slogan: e.target.value })}
                            placeholder="严谨、可复现的科研工作台"
                            className={`${fieldCls} w-[220px] sm:w-[300px]`}
                          />
                        }
                      />
                    </SettingsGroup>

                    <SettingsGroup
                      title="实验室与高级功能"
                      description="默认关闭，界面只保留核心科研流程；开启后可无损恢复高级编排工作台与开发者配置。"
                    >
                      <SettingsRow
                        title="实验室 / 高级编排功能"
                        description="显示科研看板、科研冲刺、方案编排、头脑风暴、科研绘图、技能中心、自主探索、定时任务与多 Agent 调度台，以及高级设置项。"
                        control={
                          <ToggleSwitch
                            checked={labsEnabled}
                            onChange={(checked) => {
                              onLabsChange?.(checked);
                              try {
                                window.dispatchEvent(new CustomEvent('probelab-labs-change', { detail: checked }));
                              } catch {
                                // ignore
                              }
                            }}
                            ariaLabel="实验室 / 高级编排功能"
                          />
                        }
                      />
                    </SettingsGroup>
                  </div>
                )}

                {tab === 'chat' && !labsEnabled && (
                  <div data-testid="settings-model-sections" className="pb-1">
                    <SegmentedControl
                      mode="radiogroup"
                      size="sm"
                      ariaLabel="模型配置分区"
                      value={modelSection}
                      onChange={(v) => setModelSection(v as 'primary' | 'pool' | 'cli')}
                      options={[
                        { value: 'primary', label: '主对话模型' },
                        { value: 'pool', label: '多模型池' },
                        { value: 'cli', label: 'CLI 工具' },
                      ]}
                    />
                  </div>
                )}

                {tab === 'chat' && (labsEnabled || modelSection === 'primary') && (
                  <div className="space-y-4 pb-6">
                    {/* Quick-Fill Vendor Preset Chips */}
                    <div
                      data-testid="settings-vendor-quickfill"
                      className="flex flex-wrap items-center gap-1.5 px-0.5"
                    >
                      <span className="text-[12px] mr-1" style={{ color: 'var(--dl-text-muted)' }}>
                        快捷填入厂商：
                      </span>
                      {PRIMARY_VENDOR_CHIPS.map((chip) => {
                        const matched =
                          baseUrl.trim().replace(/\/+$/, '') === chip.baseUrl.replace(/\/+$/, '') &&
                          providerType === chip.providerType;
                        return (
                          <button
                            key={chip.id}
                            type="button"
                            data-testid={`vendor-chip-${chip.id}`}
                            onClick={() => {
                              setProviderType(chip.providerType);
                              setBaseUrl(chip.baseUrl);
                              setModel(chip.model);
                            }}
                            className={`dl-btn dl-btn-sm ${matched ? 'dl-btn-secondary' : 'dl-btn-outline'}`}
                            style={{
                              borderColor: matched ? 'var(--dl-border-strong)' : 'var(--dl-border)',
                            }}
                          >
                            {matched && <Check className="h-3 w-3" />}
                            <span>{chip.label}</span>
                          </button>
                        );
                      })}
                    </div>

                    <p
                      data-testid="local-openai-hint"
                      className="px-[15px] text-[12px] leading-relaxed"
                      style={{ color: 'var(--dl-text-muted)' }}
                    >
                      兼容 OpenAI / Anthropic 接口及自备本机服务（如 llama.cpp / Ollama）：本地地址填{' '}
                      <span className="font-mono">http://127.0.0.1:8080/v1</span>（Ollama 默认{' '}
                      <span className="font-mono">http://127.0.0.1:11434/v1</span>，API Key 可留空）；便携包不包含模型权重或推理程序。
                    </p>

                    <SettingsGroup title="接口与鉴权">
                      <SettingsRow
                        title="接口协议"
                        control={
                          <select
                            value={providerType}
                            onChange={(e) => setProviderType(e.target.value as 'openai' | 'anthropic')}
                            className={`${fieldCls} w-[190px]`}
                          >
                            <option value="openai">OpenAI 兼容</option>
                            <option value="anthropic">Anthropic 兼容</option>
                          </select>
                        }
                      />
                      <SettingsRow
                        title="API Base URL"
                        control={
                          <input
                            value={baseUrl}
                            onChange={(e) => setBaseUrl(e.target.value)}
                            placeholder="https://api.openai.com/v1"
                            className={`${fieldCls} font-mono w-[240px] sm:w-[340px]`}
                          />
                        }
                      />
                      <SettingsRow
                        title="API Key"
                        badge={
                          config?.chat.has_api_key ? (
                            <Badge variant="ok" size="sm" mono>
                              已保存 {config.chat.api_key_preview}
                            </Badge>
                          ) : undefined
                        }
                        description={config?.chat.has_api_key ? '留空保持当前已保存密钥' : '本机回环地址可留空'}
                        control={
                          <input
                            type="password"
                            value={apiKey}
                            onChange={(e) => setApiKey(e.target.value)}
                            placeholder={config?.chat.has_api_key ? '••••••••' : 'sk-...'}
                            className={`${fieldCls} font-mono w-[240px] sm:w-[340px]`}
                          />
                        }
                      />
                      <SettingsRow
                        title="模型 ID"
                        control={
                          <div className="flex items-center gap-2">
                            <input
                              value={model}
                              onChange={(e) => setModel(e.target.value)}
                              placeholder="gpt-4o"
                              className={`${fieldCls} font-mono w-[180px] sm:w-[230px]`}
                            />
                            <button
                              type="button"
                              onClick={handleFetchModels}
                              disabled={loadingModels}
                              className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
                            >
                              {loadingModels ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <RefreshCw className="h-3.5 w-3.5" />
                              )}
                              <span>拉取</span>
                            </button>
                          </div>
                        }
                        below={
                          models.length > 0 ? (
                            <div className="pt-1 space-y-2">
                              <div className="relative">
                                <Search
                                  className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                                  style={{ color: 'var(--dl-text-muted)' }}
                                />
                                <input
                                  value={modelSearch}
                                  onChange={(e) => setModelSearch(e.target.value)}
                                  placeholder={`筛选 ${models.length} 个模型…`}
                                  className={`${fieldCls} pl-8`}
                                />
                              </div>
                              <div className="max-h-36 overflow-y-auto flex flex-wrap gap-1.5">
                                {filteredModels.slice(0, 60).map((m) => (
                                  <button
                                    key={m.id}
                                    type="button"
                                    onClick={() => setModel(m.id)}
                                    className="dl-interactive rounded-md px-2 py-1 text-[12px] font-mono border"
                                    style={{
                                      borderColor: model === m.id ? 'var(--dl-border-strong)' : 'var(--dl-border-soft)',
                                      backgroundColor: model === m.id ? 'var(--dl-sel)' : 'transparent',
                                      color: 'var(--dl-text)',
                                    }}
                                  >
                                    {m.id}
                                  </button>
                                ))}
                              </div>
                            </div>
                          ) : undefined
                        }
                      />
                    </SettingsGroup>

                    <SettingsGroup title="推理参数与测试">
                      <SettingsRow
                        title="上下文窗口（Tokens）"
                        description="控制单次推理可装载的对话与文件上下文上限"
                        highlighted={Boolean(highlightedSettingTitle && '上下文窗口'.includes(highlightedSettingTitle))}
                        onReset={contextWindow !== 256000 ? () => setContextWindow(256000) : undefined}
                        control={
                          <select
                            value={contextWindow}
                            onChange={(e) => setContextWindow(Number(e.target.value))}
                            className={`${fieldCls} w-[132px] dl-tabular`}
                          >
                            <option value={128000}>128K</option>
                            <option value={256000}>256K</option>
                            <option value={512000}>512K</option>
                            <option value={1000000}>1M</option>
                          </select>
                        }
                      />
                      <SettingsRow
                        title="最大推理轮次"
                        description="单次任务允许连续调用工具的最大回合数（5–160）"
                        highlighted={Boolean(highlightedSettingTitle && '最大推理轮次'.includes(highlightedSettingTitle))}
                        onReset={maxTurns !== 40 ? () => setMaxTurns(40) : undefined}
                        control={
                          <div className="flex items-center gap-1.5">
                            <input
                              type="number"
                              min={5}
                              max={160}
                              value={maxTurns}
                              onChange={(e) => setMaxTurns(Number(e.target.value))}
                              className={`${fieldCls} w-[82px] text-right font-mono dl-tabular`}
                              aria-label="最大推理轮次"
                            />
                            <span className="text-[12px]" style={{ color: 'var(--dl-text-muted)' }}>
                              轮
                            </span>
                          </div>
                        }
                      />
                      <SettingsRow
                        title="连通性测试"
                        description="自动保存当前表单并发送一次轻量健康探测"
                        control={
                          <button
                            type="button"
                            onClick={handleTest}
                            disabled={testing || saving}
                            className="dl-btn dl-btn-sm dl-btn-outline"
                          >
                            {testing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                            <span>保存并测试</span>
                          </button>
                        }
                      />
                    </SettingsGroup>
                  </div>
                )}

                {tab === 'image' && (
                  <div className="space-y-5 pb-6">
                    <SettingsGroup
                      title="凭证与接口"
                      description="与对话推理模型双轨独立运行；离线光栅图转 SVG 无需 API Key。"
                    >
                      <SettingsRow
                        title="复用对话模型凭证"
                        description="关闭后可单独配置生图接口 Base URL 与 API Key"
                        control={
                          <ToggleSwitch
                            checked={imgReuse}
                            onChange={setImgReuse}
                            ariaLabel="复用对话模型凭证"
                          />
                        }
                      />
                      {!imgReuse && (
                        <>
                          <SettingsRow
                            title="生图 Base URL"
                            control={
                              <input
                                value={imgBaseUrl}
                                onChange={(e) => setImgBaseUrl(e.target.value)}
                                placeholder="https://api.openai.com/v1"
                                className={`${fieldCls} font-mono w-[240px] sm:w-[320px]`}
                              />
                            }
                          />
                          <SettingsRow
                            title="生图 API Key"
                            description="留空保持当前已保存密钥"
                            control={
                              <input
                                type="password"
                                value={imgApiKey}
                                onChange={(e) => setImgApiKey(e.target.value)}
                                placeholder="••••••••"
                                className={`${fieldCls} font-mono w-[240px] sm:w-[320px]`}
                              />
                            }
                          />
                        </>
                      )}
                    </SettingsGroup>

                    <SettingsGroup title="模型与默认参数">
                      <SettingsRow
                        title="图像模型 ID"
                        control={
                          <div className="flex items-center gap-2">
                            <input
                              value={imgModel}
                              onChange={(e) => setImgModel(e.target.value)}
                              placeholder="gpt-image-1"
                              className={`${fieldCls} font-mono w-[180px] sm:w-[230px]`}
                            />
                            <button
                              type="button"
                              onClick={handleFetchImageModels}
                              disabled={loadingImgModels}
                              className="dl-btn dl-btn-sm dl-btn-outline shrink-0"
                            >
                              {loadingImgModels ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <RefreshCw className="h-3.5 w-3.5" />
                              )}
                              <span>拉取</span>
                            </button>
                          </div>
                        }
                        below={
                          imageCandidates.length > 0 ? (
                            <div className="max-h-32 overflow-y-auto flex flex-wrap gap-1.5 pt-1">
                              {imageCandidates.slice(0, 60).map((m) => (
                                <button
                                  key={m.id}
                                  type="button"
                                  onClick={() => setImgModel(m.id)}
                                  className="dl-interactive rounded-md border px-2 py-1 text-[12px] font-mono"
                                  style={{
                                    borderColor: imgModel === m.id ? 'var(--dl-border-strong)' : 'var(--dl-border-soft)',
                                    backgroundColor: imgModel === m.id ? 'var(--dl-sel)' : 'transparent',
                                    color: 'var(--dl-text)',
                                  }}
                                >
                                  {m.id}
                                </button>
                              ))}
                            </div>
                          ) : undefined
                        }
                      />
                      <SettingsRow
                        title="默认出图比例"
                        control={
                          <select
                            value={imgSize}
                            onChange={(e) => setImgSize(e.target.value)}
                            className={`${fieldCls} w-[190px] dl-tabular`}
                          >
                            <option value="1024x1024">1024×1024 (1:1)</option>
                            <option value="1536x1024">1536×1024 (3:2 横版)</option>
                            <option value="1024x1536">1024×1536 (2:3 竖版)</option>
                            <option value="1792x1024">1792×1024 (16:9 宽屏)</option>
                          </select>
                        }
                      />
                    </SettingsGroup>
                  </div>
                )}

                {(tab === 'pool' || (tab === 'chat' && !labsEnabled && modelSection === 'pool')) && (
                  <div className="space-y-5 pb-6" data-testid="settings-model-pool-section">
                    <SettingsGroup
                      title="快速添加主流预设"
                      description="支持 DeepSeek、GPT、Claude、Gemini、通义千问及本机 Ollama，保存后可用于圆桌讨论。"
                    >
                      <SettingsRow
                        title="厂商预设"
                        below={
                          <div className="flex flex-wrap gap-1.5">
                            {(config?.vendor_presets || []).map((preset) => (
                              <button
                                key={preset.vendor}
                                type="button"
                                onClick={() => addPresetModel(preset)}
                                className="dl-btn dl-btn-sm dl-btn-outline"
                              >
                                <Plus className="h-3 w-3" />
                                <span>{preset.label}</span>
                              </button>
                            ))}
                          </div>
                        }
                      />
                    </SettingsGroup>

                    <SettingsGroup
                      title="已配置模型"
                      note={modelPool.length > 0 ? `${modelPool.length} 个` : undefined}
                    >
                      {modelPool.length === 0 ? (
                        <EmptyState
                          compact
                          icon={<Users className="h-5 w-5" />}
                          title="尚未添加扩展模型"
                          description="点击上方厂商预设快速添加，保存后即可在头脑风暴与对话中并发讨论。"
                        />
                      ) : (
                        <div className="dl-hairline-list">
                          {modelPool.map((item) => (
                            <div key={item.id} className="px-[14px] py-3 space-y-2.5">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2.5 min-w-0 flex-1">
                                  <ToggleSwitch
                                    checked={item.enabled}
                                    onChange={(checked) => updatePoolItem(item.id, { enabled: checked })}
                                    ariaLabel={`启用 ${item.name}`}
                                  />
                                  <input
                                    value={item.name}
                                    onChange={(e) => updatePoolItem(item.id, { name: e.target.value })}
                                    placeholder="模型显示名称"
                                    className="bg-transparent text-[13.5px] font-medium outline-none flex-1 min-w-[140px]"
                                    style={{ color: 'var(--dl-text)' }}
                                  />
                                  {item.is_local && (
                                    <Badge variant="ok" size="sm">
                                      本机
                                    </Badge>
                                  )}
                                </div>
                                <div className="flex items-center gap-1.5 shrink-0">
                                  <button
                                    type="button"
                                    disabled={testingPoolId === item.id}
                                    onClick={() => void handleTestPoolItem(item)}
                                    className="dl-btn dl-btn-sm dl-btn-outline"
                                  >
                                    {testingPoolId === item.id ? (
                                      <Loader2 className="h-3 w-3 animate-spin" />
                                    ) : (
                                      <Play className="h-3 w-3" />
                                    )}
                                    <span>测试</span>
                                  </button>
                                  <IconButton
                                    size="sm"
                                    danger
                                    label={`移除 ${item.name}`}
                                    icon={<Trash2 className="h-3.5 w-3.5" />}
                                    onClick={() => setModelPool((prev) => prev.filter((m) => m.id !== item.id))}
                                  />
                                </div>
                              </div>

                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pl-[42px]">
                                <label className="block space-y-1">
                                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                    模型 ID
                                  </span>
                                  <input
                                    value={item.model}
                                    onChange={(e) => updatePoolItem(item.id, { model: e.target.value })}
                                    placeholder="deepseek-reasoner / gpt-4o"
                                    className={`${fieldCls} font-mono`}
                                  />
                                </label>
                                <label className="block space-y-1">
                                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                    接口协议
                                  </span>
                                  <select
                                    value={item.provider_type}
                                    onChange={(e) =>
                                      updatePoolItem(item.id, {
                                        provider_type: e.target.value as 'openai' | 'anthropic',
                                      })
                                    }
                                    className={fieldCls}
                                  >
                                    <option value="openai">OpenAI 兼容</option>
                                    <option value="anthropic">Anthropic</option>
                                  </select>
                                </label>
                                <label className="block space-y-1">
                                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                    Base URL
                                  </span>
                                  <input
                                    value={item.base_url}
                                    onChange={(e) => updatePoolItem(item.id, { base_url: e.target.value })}
                                    className={`${fieldCls} font-mono`}
                                  />
                                </label>
                                <label className="block space-y-1">
                                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                    API Key {item.has_api_key ? `(${item.api_key_preview || '已保存'})` : ''}
                                  </span>
                                  <input
                                    type="password"
                                    value={item.api_key || ''}
                                    onChange={(e) => updatePoolItem(item.id, { api_key: e.target.value })}
                                    placeholder={item.is_local ? '本机免填' : item.has_api_key ? '留空保持' : 'sk-...'}
                                    className={`${fieldCls} font-mono`}
                                  />
                                </label>
                                <label className="block space-y-1 sm:col-span-2">
                                  <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                    圆桌研讨角色设定
                                  </span>
                                  <input
                                    value={item.role_hint}
                                    onChange={(e) => updatePoolItem(item.id, { role_hint: e.target.value })}
                                    placeholder="如：深度数学推演 / 严苛同行评议"
                                    className={fieldCls}
                                  />
                                </label>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </SettingsGroup>
                  </div>
                )}

                {(tab === 'cli' || (tab === 'chat' && !labsEnabled && modelSection === 'cli')) && (
                  <div className="space-y-5 pb-6" data-testid="settings-model-cli-section">
                    <p className="px-[15px] text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                      Bridge 自动注入 <span className="font-mono">.probelab/bridge.json</span>（文献检索、产物推送与隐私脱敏端点）。可留空复用本机登录，或展开条目覆盖模型与密钥。
                    </p>

                    <SettingsGroup
                      title="本机 CLI 智能体"
                      note={`${readyCliCount}/${cliAgents.length} 就绪`}
                      actions={
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={refreshingCli}
                            onClick={() => void handleRefreshCli()}
                            className="dl-btn dl-btn-sm dl-btn-outline"
                          >
                            <RefreshCw className={`h-3 w-3 ${refreshingCli ? 'animate-spin' : ''}`} />
                            <span>重新探测</span>
                          </button>
                          <button
                            type="button"
                            onClick={addCustomCliAgent}
                            className="dl-btn dl-btn-sm dl-btn-primary"
                          >
                            <Plus className="h-3.5 w-3.5" />
                            <span>自定义 CLI</span>
                          </button>
                        </div>
                      }
                    >
                      {cliAgents.length === 0 ? (
                        <EmptyState
                          compact
                          icon={<Terminal className="h-5 w-5" />}
                          title="暂无 CLI 配置"
                          description="点击「重新探测」扫描本机环境，或添加自定义 CLI。"
                        />
                      ) : (
                        <div className="dl-hairline-list">
                          {cliAgents.map((agent) => {
                            const expanded = Boolean(expandedCliIds[agent.id]);
                            return (
                              <div key={agent.id} className="px-[14px] py-3 space-y-2.5">
                                <div className="flex items-center justify-between gap-2">
                                  <div className="flex items-center gap-2 min-w-0 flex-1">
                                    <button
                                      type="button"
                                      onClick={() => toggleCliExpand(agent.id)}
                                      aria-label={expanded ? `收起 ${agent.name}` : `展开 ${agent.name}`}
                                      className="p-0.5 rounded hover:bg-[var(--dl-hover)] shrink-0"
                                      style={{ color: 'var(--dl-text-muted)' }}
                                    >
                                      {expanded ? (
                                        <ChevronDown className="h-3.5 w-3.5" />
                                      ) : (
                                        <ChevronRight className="h-3.5 w-3.5" />
                                      )}
                                    </button>
                                    <ToggleSwitch
                                      checked={agent.enabled}
                                      onChange={(checked) => updateCliItem(agent.id, { enabled: checked })}
                                      ariaLabel={`启用 ${agent.name}`}
                                    />
                                    <input
                                      value={agent.name}
                                      onChange={(e) => updateCliItem(agent.id, { name: e.target.value })}
                                      className="bg-transparent text-[13px] font-medium outline-none min-w-[90px] flex-1"
                                      style={{ color: 'var(--dl-text)' }}
                                    />
                                    <Badge variant={agent.detected ? 'ok' : 'warn'} dot size="sm">
                                      {agent.detected ? `就绪 ${agent.version || ''}`.trim() : '未检测到'}
                                    </Badge>
                                  </div>
                                  <div className="flex items-center gap-1.5 shrink-0">
                                    <button
                                      type="button"
                                      disabled={testingCliId === agent.id}
                                      onClick={() => void handleTestCli(agent)}
                                      className="dl-btn dl-btn-sm dl-btn-outline"
                                    >
                                      {testingCliId === agent.id ? (
                                        <Loader2 className="h-3 w-3 animate-spin" />
                                      ) : (
                                        <Play className="h-3 w-3" />
                                      )}
                                      <span>探测</span>
                                    </button>
                                    {agent.kind === 'custom' && (
                                      <IconButton
                                        size="sm"
                                        danger
                                        label={`移除 ${agent.name}`}
                                        icon={<Trash2 className="h-3.5 w-3.5" />}
                                        onClick={() =>
                                          setCliAgents((prev) => prev.filter((a) => a.id !== agent.id))
                                        }
                                      />
                                    )}
                                  </div>
                                </div>

                                <div
                                  className="pl-[62px] text-[12px] font-mono truncate"
                                  style={{ color: 'var(--dl-text-muted)' }}
                                >
                                  {agent.resolved_path || agent.install_hint || '点击左侧箭头展开高级配置'}
                                </div>

                                {expanded && (
                                  <div className="pl-[62px] pt-1 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                                    <label className="block space-y-1">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        默认模型 ID
                                      </span>
                                      <input
                                        value={agent.default_model}
                                        onChange={(e) => updateCliItem(agent.id, { default_model: e.target.value })}
                                        placeholder="留空跟随本机 CLI"
                                        className={`${fieldCls} font-mono`}
                                      />
                                    </label>
                                    <label className="block space-y-1">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        可选模型清单（逗号分隔）
                                      </span>
                                      <input
                                        value={agent.models_text ?? (agent.models || []).join(', ')}
                                        onChange={(e) => updateCliItem(agent.id, { models_text: e.target.value })}
                                        placeholder="model-a, model-b"
                                        className={`${fieldCls} font-mono`}
                                      />
                                    </label>
                                    <label className="block space-y-1">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        独立 API Key {agent.has_api_key ? `(${agent.api_key_preview})` : ''}
                                      </span>
                                      <input
                                        type="password"
                                        value={agent.api_key || ''}
                                        onChange={(e) => updateCliItem(agent.id, { api_key: e.target.value })}
                                        placeholder={`注入 ${agent.api_key_env || 'OPENAI_API_KEY'}`}
                                        className={`${fieldCls} font-mono`}
                                      />
                                    </label>
                                    <label className="block space-y-1">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        自定义 Base URL
                                      </span>
                                      <input
                                        value={agent.base_url}
                                        onChange={(e) => updateCliItem(agent.id, { base_url: e.target.value })}
                                        placeholder={`注入 ${agent.base_url_env || 'OPENAI_BASE_URL'}`}
                                        className={`${fieldCls} font-mono`}
                                      />
                                    </label>
                                    <label className="block space-y-1">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        默认执行权限
                                      </span>
                                      <select
                                        value={agent.permission_mode}
                                        onChange={(e) =>
                                          updateCliItem(agent.id, {
                                            permission_mode: e.target.value as CliPermissionMode,
                                          })
                                        }
                                        className={fieldCls}
                                      >
                                        <option value="ask">只读规划 / 审批 (Ask)</option>
                                        <option value="workspace">工作区自主读写 (Workspace)</option>
                                        <option value="full_access">完全本机权限 (Full Access)</option>
                                      </select>
                                    </label>
                                    <label className="block space-y-1">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        可执行文件路径覆盖
                                      </span>
                                      <input
                                        value={agent.executable}
                                        onChange={(e) => updateCliItem(agent.id, { executable: e.target.value })}
                                        placeholder={agent.resolved_path || '自动探测 PATH'}
                                        className={`${fieldCls} font-mono`}
                                      />
                                    </label>
                                    {agent.kind === 'custom' && (
                                      <>
                                        <label className="block space-y-1">
                                          <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                            命令参数模板
                                          </span>
                                          <input
                                            value={agent.command_template || ''}
                                            onChange={(e) =>
                                              updateCliItem(agent.id, { command_template: e.target.value })
                                            }
                                            placeholder="--model {model} -p {prompt}"
                                            className={`${fieldCls} font-mono`}
                                          />
                                        </label>
                                        <label className="block space-y-1">
                                          <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                            密钥环境变量名
                                          </span>
                                          <input
                                            value={agent.api_key_env}
                                            onChange={(e) => updateCliItem(agent.id, { api_key_env: e.target.value })}
                                            placeholder="OPENAI_API_KEY"
                                            className={`${fieldCls} font-mono`}
                                          />
                                        </label>
                                      </>
                                    )}
                                    <label className="block space-y-1 sm:col-span-2">
                                      <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                                        圆桌研讨角色设定
                                      </span>
                                      <input
                                        value={agent.role_hint}
                                        onChange={(e) => updateCliItem(agent.id, { role_hint: e.target.value })}
                                        className={fieldCls}
                                      />
                                    </label>
                                    <div className="sm:col-span-2 pt-0.5">
                                      <ToggleSwitch
                                        checked={agent.is_local}
                                        onChange={(checked) => updateCliItem(agent.id, { is_local: checked })}
                                        label="本机私有模型（允许在纯本地隐私模式下运行）"
                                      />
                                    </div>
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </SettingsGroup>
                  </div>
                )}

                {tab === 'privacy' && (
                  <div className="space-y-3.5 pb-6">
                    {/* Compact Key Status & Protection Mode Row */}
                    <SettingsGroup title="密钥状态与防护模式">
                      <div className="grid grid-cols-1 sm:grid-cols-2 divide-y sm:divide-y-0 sm:divide-x divide-[var(--dl-border-soft)]">
                        <div className="px-[14px] py-2.5 flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                              对话模型密钥
                            </div>
                            <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                              {config?.chat.has_api_key ? '已保存在本机配置' : '未配置（离线核查不受影响）'}
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <Badge variant={config?.chat.has_api_key ? 'ok' : 'warn'} size="sm" mono>
                              {config?.chat.has_api_key
                                ? `已保存 ${config.chat.api_key_preview || ''}`.trim()
                                : '未配置'}
                            </Badge>
                            <button
                              type="button"
                              onClick={() => requestTabChange('chat')}
                              className="dl-btn dl-btn-sm dl-btn-outline"
                            >
                              配置
                            </button>
                          </div>
                        </div>

                        <div className="px-[14px] py-2.5 flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <div className="text-[12.5px] font-medium" style={{ color: 'var(--dl-text)' }}>
                              本机 CLI 智能体
                            </div>
                            <div className="text-[11.5px] truncate" style={{ color: 'var(--dl-text-muted)' }}>
                              复用本机登录态，独立密钥于模型页管理
                            </div>
                          </div>
                          <Badge variant={readyCliCount > 0 ? 'ok' : 'neutral'} size="sm">
                            {readyCliCount > 0 ? `${readyCliCount} 个就绪` : '未检测到'}
                          </Badge>
                        </div>
                      </div>
                      <SettingsRow
                        title="外发隐私策略"
                        description={PRIVACY_MODE_DESC[privacy.mode]}
                        highlighted={Boolean(highlightedSettingTitle && '外发隐私策略'.includes(highlightedSettingTitle))}
                        onReset={
                          privacy.mode !== 'shield'
                            ? () => setPrivacy((p) => ({ ...p, mode: 'shield' }))
                            : undefined
                        }
                        control={
                          <SegmentedControl
                            mode="radiogroup"
                            size="sm"
                            ariaLabel="外发隐私策略"
                            value={privacy.mode}
                            onChange={(v) => setPrivacy((p) => ({ ...p, mode: v as PrivacyMode }))}
                            options={[
                              { value: 'shield', label: '双向脱敏' },
                              { value: 'local_only', label: '纯本地隔离' },
                              { value: 'off', label: '标准直连' },
                            ]}
                          />
                        }
                      />
                    </SettingsGroup>

                    {/* Compact 2-Column Switch Grid so Custom Terms & Live Sandbox fit above the fold */}
                    <SettingsGroup title="脱敏与防训练规则">
                      <div
                        data-testid="privacy-rules-grid"
                        className="grid grid-cols-1 sm:grid-cols-2"
                      >
                        {(
                          [
                            ['send_no_train_headers', '零存储 / 拒绝训练请求头', '附加 store=false 与 X-No-Train'],
                            ['mask_custom_terms', '伪装自定义保密词库', '替换未发表化合物与课题代号'],
                            ['mask_file_paths', '脱敏本机绝对文件路径', '遮蔽 C:\\Users\\... 与 /home/...'],
                            ['mask_pii', '脱敏个人与机构信息', '邮箱、手机号与非本机 IP'],
                            ['mask_bio_sequences', '脱敏长生物序列', '≥24 位 DNA / 蛋白氨基酸序列'],
                            ['mask_smiles', '脱敏 SMILES 分子结构式', '识别并替换化学结构串'],
                            ['obfuscate_numbers', '脱敏高精度实验数值', '替换 ≥3 位小数的未发表测量值'],
                            ['restore_in_response', '返回后本机无损还原', '自动把占位符还原为原始实体'],
                          ] as [keyof PrivacySettings, string, string][]
                        ).map(([key, title, desc], idx) => (
                          <div
                            key={key}
                            className={`px-[14px] py-2 flex items-center justify-between gap-2.5 border-b ${
                              idx >= 6 ? 'sm:border-b-0' : ''
                            } ${idx === 7 ? 'border-b-0' : ''} ${idx % 2 === 0 ? 'sm:border-r' : ''}`}
                            style={{ borderColor: 'var(--dl-border-soft)' }}
                          >
                            <div className="min-w-0">
                              <div className="text-[12.5px] font-medium leading-snug truncate" style={{ color: 'var(--dl-text)' }}>
                                {title}
                              </div>
                              <div className="text-[11.5px] leading-snug truncate" style={{ color: 'var(--dl-text-muted)' }}>
                                {desc}
                              </div>
                            </div>
                            <ToggleSwitch
                              checked={Boolean(privacy[key])}
                              onChange={(checked) => setPrivacy((p) => ({ ...p, [key]: checked }))}
                              ariaLabel={title}
                            />
                          </div>
                        ))}
                      </div>
                    </SettingsGroup>

                    <SettingsGroup
                      title="自定义保密词库"
                      note={privacy.custom_terms.length > 0 ? `${privacy.custom_terms.length} 条` : undefined}
                    >
                      <SettingsRow
                        title="新增敏感词规则"
                        below={
                          <div className="space-y-2.5">
                            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
                              <input
                                value={newTermText}
                                onChange={(e) => setNewTermText(e.target.value)}
                                placeholder="敏感词（如 Comp-X99）"
                                className={`${fieldCls} sm:col-span-4`}
                              />
                              <select
                                value={newTermCategory}
                                onChange={(e) => setNewTermCategory(e.target.value as PrivacyTermRule['category'])}
                                className={`${fieldCls} sm:col-span-3`}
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
                                placeholder="可选别名"
                                className={`${fieldCls} sm:col-span-3`}
                              />
                              <button
                                type="button"
                                onClick={handleAddPrivacyTerm}
                                className="dl-btn dl-btn-primary sm:col-span-2 h-[32px]"
                              >
                                添加
                              </button>
                            </div>
                            {privacy.custom_terms.length > 0 && (
                              <div className="flex flex-wrap gap-1.5">
                                {privacy.custom_terms.map((rule) => (
                                  <span
                                    key={rule.term}
                                    className="dl-pill-quiet inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px]"
                                  >
                                    <span className="font-medium" style={{ color: 'var(--dl-text)' }}>
                                      {rule.term}
                                    </span>
                                    <span style={{ color: 'var(--dl-text-muted)' }}>→</span>
                                    <span className="font-mono">
                                      {rule.alias || `[${rule.category.toUpperCase()}]`}
                                    </span>
                                    <button
                                      type="button"
                                      aria-label={`移除 ${rule.term}`}
                                      onClick={() =>
                                        setPrivacy((p) => ({
                                          ...p,
                                          custom_terms: p.custom_terms.filter((t) => t.term !== rule.term),
                                        }))
                                      }
                                      className="opacity-65 hover:opacity-100"
                                    >
                                      <X className="h-3 w-3" />
                                    </button>
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        }
                      />
                    </SettingsGroup>

                    <SettingsGroup
                      title="实时脱敏演练箱"
                      description="纯本地模拟，不产生任何外发请求。"
                      actions={
                        <button
                          type="button"
                          disabled={runningSim}
                          onClick={() => void handleRunPrivacyPreview()}
                          className="dl-btn dl-btn-sm dl-btn-primary"
                        >
                          {runningSim ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <ShieldCheck className="h-3 w-3" />
                          )}
                          <span>模拟脱敏预览</span>
                        </button>
                      }
                    >
                      <SettingsRow
                        title="模拟输入文本"
                        below={
                          <div className="space-y-3">
                            <textarea
                              rows={2}
                              value={simText}
                              onChange={(e) => setSimText(e.target.value)}
                              className={textareaCls}
                            />
                            {simResult && (
                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[12.5px]">
                                <div
                                  className="rounded-lg p-3 space-y-1"
                                  style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                                >
                                  <div className="font-medium" style={{ color: 'var(--dl-text)' }}>
                                    {simResult.blocked
                                      ? '已触发纯本地硬隔离拦截'
                                      : `外发伪装文本（隐藏 ${simResult.total_masked} 处）`}
                                  </div>
                                  <div
                                    className="font-mono whitespace-pre-wrap break-words text-[12px]"
                                    style={{ color: 'var(--dl-text-secondary)' }}
                                  >
                                    {simResult.blocked ? 'BLOCKED BY LOCAL-ONLY FIREWALL' : simResult.sanitized_text}
                                  </div>
                                </div>
                                <div
                                  className="rounded-lg p-3 space-y-1"
                                  style={{ backgroundColor: 'var(--dl-wash-bg)' }}
                                >
                                  <div className="font-medium" style={{ color: 'var(--dl-status-ok)' }}>
                                    本地无损还原效果
                                  </div>
                                  <div
                                    className="whitespace-pre-wrap break-words text-[12px]"
                                    style={{ color: 'var(--dl-text-secondary)' }}
                                  >
                                    {simResult.blocked ? '请切换本地模型执行。' : simResult.restored_text}
                                  </div>
                                </div>
                              </div>
                            )}
                          </div>
                        }
                      />
                    </SettingsGroup>

                    {audits.length > 0 && (
                      <SettingsGroup
                        title="最近本地外发审计"
                        note={`${audits.slice(0, 8).length} 条`}
                        description="仅存本机内存，不上传。"
                      >
                        <div className="dl-hairline-list max-h-40 overflow-y-auto">
                          {audits.slice(0, 8).map((a, idx) => (
                            <div
                              key={`${a.ts}-${idx}`}
                              className="px-[14px] py-2 flex items-center justify-between gap-2 text-[12px]"
                            >
                              <span className="font-mono truncate" style={{ color: 'var(--dl-text)' }}>
                                {a.model || a.target_host} ({a.target_host})
                              </span>
                              <Badge
                                variant={a.blocked ? 'err' : a.is_local ? 'ok' : 'neutral'}
                                size="sm"
                              >
                                {a.blocked ? '已拦截' : a.is_local ? '本机直连' : `脱敏 ${a.total_masked}`}
                              </Badge>
                            </div>
                          ))}
                        </div>
                      </SettingsGroup>
                    )}
                  </div>
                )}

                {tab === 'workspace' && (
                  <div className="space-y-5 pb-6">
                    <SettingsGroup
                      title="默认科研工作区"
                      description="所有会话产物、代码脚本、论文源码与科学图表均保存在独立隔离目录中。"
                    >
                      <SettingsRow
                        title="默认沙箱目录"
                        below={
                          <div className="flex gap-2">
                            <input
                              value={workspaceDir}
                              onChange={(e) => setWorkspaceDir(e.target.value)}
                              className={`${fieldCls} font-mono`}
                            />
                            {window.deeplabDesktop?.pickDirectory && (
                              <button
                                type="button"
                                onClick={async () => {
                                  const picked = await window.deeplabDesktop?.pickDirectory();
                                  if (picked) setWorkspaceDir(picked);
                                }}
                                className="dl-btn dl-btn-outline h-[32px] shrink-0"
                              >
                                <FolderOpen className="h-3.5 w-3.5" />
                                <span>选择</span>
                              </button>
                            )}
                          </div>
                        }
                      />
                    </SettingsGroup>

                    {hardware && (
                      <SettingsGroup title="本机算力与运行环境">
                        <SettingsRow
                          title="操作系统"
                          control={
                            <span className="text-[12.5px] font-mono dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                              {hardware.os} ({hardware.arch})
                            </span>
                          }
                        />
                        <SettingsRow
                          title="Python 版本"
                          control={
                            <span className="text-[12.5px] font-mono dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                              {hardware.python}
                            </span>
                          }
                        />
                        <SettingsRow
                          title="处理器"
                          control={
                            <span className="text-[12.5px] dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                              {hardware.cpu_count} 核心
                            </span>
                          }
                        />
                        <SettingsRow
                          title="GPU 加速"
                          control={
                            <span className="text-[12.5px] dl-tabular" style={{ color: 'var(--dl-text-secondary)' }}>
                              {hardware.gpu_available ? hardware.gpu_name : 'CPU 模式'}
                            </span>
                          }
                        />
                      </SettingsGroup>
                    )}

                    <CommercialWorkspaceSection appVersion={appVersion} />

                    <div className="space-y-5 pt-1" data-testid="settings-shortcuts-section">
                      <div className="text-[12.5px] font-medium px-0.5" style={{ color: 'var(--dl-text-muted)' }}>
                        快捷键
                      </div>
                      {renderShortcuts()}
                    </div>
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

                {tab === 'shortcuts' && <div className="space-y-5 pb-6">{renderShortcuts()}</div>}
              </div>
            </div>

            {/* Pinned Feedback */}
            {feedback && (
              <div className="px-5 py-2 shrink-0">
                <StatusBanner
                  appearance="inline"
                  variant={feedback.ok ? 'success' : 'error'}
                  onDismiss={() => setFeedback(null)}
                >
                  {feedback.text}
                </StatusBanner>
              </div>
            )}

            {/* Inline Unsaved-Changes Guard (never window.confirm) */}
            {pendingNavAction && (
              <div
                data-testid="settings-unsaved-guard"
                role="alert"
                className="px-5 py-2.5 border-t flex flex-wrap items-center justify-between gap-2 text-[12.5px] dl-status-warn shrink-0 dl-fade-up"
              >
                <span>当前有未保存的设置修改，离开前是否保存？</span>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    disabled={saving}
                    onClick={async () => {
                      const act = pendingNavAction;
                      const ok = await handleSave();
                      if (ok) {
                        setPendingNavAction(null);
                        if (act.type === 'close') onClose();
                        else setTab(act.nextTab);
                      }
                    }}
                    className="dl-btn dl-btn-primary dl-btn-sm"
                  >
                    保存并继续
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const act = pendingNavAction;
                      resetFormFromConfig();
                      setPendingNavAction(null);
                      if (act.type === 'close') onClose();
                      else setTab(act.nextTab);
                    }}
                    className="dl-btn dl-btn-danger-ghost dl-btn-sm"
                  >
                    放弃修改
                  </button>
                  <button
                    type="button"
                    onClick={() => setPendingNavAction(null)}
                    className="dl-btn dl-btn-ghost dl-btn-sm"
                  >
                    留在此页
                  </button>
                </div>
              </div>
            )}

            {/* Footer */}
            <div
              className="flex items-center justify-between gap-2.5 px-5 py-3 border-t shrink-0"
              style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-card)' }}
            >
              <span className="text-[12px] flex items-center gap-1.5" style={{ color: 'var(--dl-text-muted)' }}>
                {formDirty ? (
                  <>
                    <span
                      className="h-1.5 w-1.5 rounded-full shrink-0"
                      style={{ backgroundColor: 'var(--dl-status-warn)' }}
                    />
                    <span style={{ color: 'var(--dl-text-secondary)' }}>检测到未保存修改，点击「保存设置」生效</span>
                  </>
                ) : showSaveButton ? (
                  '当前配置已同步'
                ) : (
                  '外观与实验室开关即时生效'
                )}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={requestClose}
                  className="dl-btn dl-btn-outline h-[30px]"
                >
                  关闭
                </button>
                {showSaveButton && (
                  <button
                    type="button"
                    data-testid="settings-save-btn"
                    onClick={() => void handleSave()}
                    disabled={saving}
                    className={`dl-btn h-[30px] px-4 ${formDirty ? 'dl-btn-primary' : 'dl-btn-secondary'}`}
                  >
                    {saving ? '保存中…' : '保存设置'}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
