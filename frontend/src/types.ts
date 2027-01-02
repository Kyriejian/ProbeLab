export type AppView =
  | 'auto_discovery'
  | 'projects'
  | 'boards'
  | 'missions'
  | 'plans'
  | 'replication'
  | 'brainstorm'
  | 'focused'
  | 'library'
  | 'paper'
  | 'images'
  | 'skills';

export type SidebarTreeMode = 'compact' | 'project' | 'stage' | 'category';
export type PaperSurfaceKind = 'warm' | 'pure';
export type PaperThemePresetId = 'warm' | 'pure' | 'obsidian';

export interface WorkflowControl {
  key: string;
  label: string;
  options: string[];
  default: string;
}

export interface WorkflowMode {
  id: string;
  name: string;
  label_zh: string;
  heading: string;
  placeholder: string;
  icon: string;
  controls: WorkflowControl[];
}

export interface CaseGalleryItem {
  workflow_mode: string;
  tag: string;
  title: string;
  prompt: string;
}

export interface HardwareInfo {
  os: string;
  arch: string;
  python: string;
  cpu_count: number;
  gpu_available: boolean;
  gpu_name: string | null;
}

export interface SuggestedSkillDir {
  label: string;
  path: string;
  skill_count: number;
}

export interface HealthResponse {
  ok: boolean;
  version: string;
  instance?: string;
  scheduling?: boolean;
  replication?: boolean;
  brainstorm?: boolean;
  multi_model_council?: boolean;
  cli_agents?: boolean;
  cli_bridge?: boolean;
  privacy_shield?: boolean;
  privacy_mode?: PrivacyMode;
  model_pool_count?: number;
  cli_agents_count?: number;
  research_tree?: boolean;
  research_loop?: boolean;
  lab_v2?: boolean;
  hardware: HardwareInfo;
  has_chat_api_key: boolean;
  chat_model: string;
  image_model: string;
}

export interface MetaResponse {
  capabilities?: Record<string, unknown>;
  workflow_modes: WorkflowMode[];
  case_gallery: CaseGalleryItem[];
  five_agents: { id: string; name: string; label_zh: string }[];
  disciplines: string[];
  image_templates: ImageTemplate[];
  hardware: HardwareInfo;
  suggested_skill_dirs: SuggestedSkillDir[];
}

export interface AppearanceSettings {
  preset: string;
  accent_color: string;
  surface_tint: 'pure' | 'soft' | 'warm' | 'custom';
  custom_bg: string;
  font_scale: 'compact' | 'normal' | 'comfortable';
  splash_enabled: boolean;
  brand_name: string;
  hero_slogan: string;
}

export type PrivacyMode = 'off' | 'shield' | 'local_only';

export interface ModelProfilePublic {
  id: string;
  name: string;
  vendor: string;
  provider_type: 'openai' | 'anthropic';
  base_url: string;
  has_api_key: boolean;
  api_key_preview: string;
  model: string;
  role_hint: string;
  temperature: number;
  context_window: number;
  enabled: boolean;
  is_local: boolean;
}

export interface ModelProfileInput {
  id: string;
  name: string;
  vendor: string;
  provider_type: 'openai' | 'anthropic';
  base_url: string;
  api_key?: string;
  clear_api_key?: boolean;
  model: string;
  role_hint: string;
  temperature: number;
  context_window: number;
  enabled: boolean;
  is_local: boolean;
}

export interface VendorPreset {
  vendor: string;
  label: string;
  provider_type: 'openai' | 'anthropic';
  base_url: string;
  default_model: string;
  suggested_models: string[];
  role_hint: string;
  is_local: boolean;
}

export interface PrivacyTermRule {
  term: string;
  category: 'compound' | 'project' | 'method' | 'entity' | 'custom';
  alias: string;
}

export interface PrivacySettings {
  mode: PrivacyMode;
  send_no_train_headers: boolean;
  mask_file_paths: boolean;
  mask_pii: boolean;
  mask_bio_sequences: boolean;
  mask_smiles: boolean;
  mask_custom_terms: boolean;
  obfuscate_numbers: boolean;
  restore_in_response: boolean;
  custom_terms: PrivacyTermRule[];
}

export interface PrivacyPreviewResult {
  mode: PrivacyMode;
  blocked: boolean;
  is_local: boolean;
  sanitized_text: string;
  restored_text: string;
  total_masked: number;
  counts: Record<string, number>;
  mappings: { placeholder: string; category: string; length: number }[];
}

export interface PrivacyAuditEntry {
  ts: number;
  target_host: string;
  model: string;
  mode: PrivacyMode;
  is_local: boolean;
  total_masked: number;
  counts: Record<string, number>;
  blocked: boolean;
}

export type CliAgentKind = 'claude' | 'codex' | 'opencode' | 'agy' | 'pi' | 'gemini' | 'custom';
export type CliPermissionMode = 'ask' | 'workspace' | 'full_access';
export type ReasoningEffort = 'low' | 'medium' | 'high' | 'max';

export interface CliModelEntry {
  id: string;
  label: string;
  badge: string;
  is_default?: boolean;
}

export interface CliModelGroup {
  provider: string;
  models: CliModelEntry[];
}

export interface CliAgentPublic {
  id: string;
  name: string;
  kind: CliAgentKind;
  executable: string;
  enabled: boolean;
  default_model: string;
  models: string[];
  permission_mode: CliPermissionMode;
  effort: ReasoningEffort;
  role_hint: string;
  has_api_key: boolean;
  api_key_preview: string;
  api_key_env: string;
  base_url: string;
  base_url_env: string;
  extra_args: string[];
  extra_env: Record<string, string>;
  command_template: string;
  timeout_sec: number;
  is_local: boolean;
  // Live detection metadata from /api/cli-agents
  detected?: boolean;
  resolved_path?: string;
  version?: string;
  install_hint?: string;
  model_hints?: Record<string, string>;
  connected_providers?: string[];
  model_groups?: CliModelGroup[];
  discovered_models?: string[];
  host_default_model?: string;
  status_note?: string;
}

export interface CliAgentInput {
  id: string;
  name: string;
  kind: CliAgentKind;
  executable: string;
  enabled: boolean;
  default_model: string;
  models: string[];
  permission_mode: CliPermissionMode;
  effort: ReasoningEffort;
  role_hint: string;
  api_key?: string;
  clear_api_key?: boolean;
  api_key_env: string;
  base_url: string;
  base_url_env: string;
  extra_args?: string[];
  extra_env?: Record<string, string>;
  command_template?: string;
  timeout_sec?: number;
  is_local: boolean;
}

export interface CouncilEntry {
  profile_id: string;
  engine?: 'api' | 'cli';
  name: string;
  vendor: string;
  model: string;
  role: string;
  is_local: boolean;
  status: 'thinking' | 'done' | 'error' | 'blocked';
  source: 'live_model' | 'live_cli' | 'offline_role';
  statement: string;
  critique: string;
  reasoning: string;
  error: string;
  elapsed_ms: number;
  privacy?: {
    mode?: string;
    total_masked?: number;
    is_local?: boolean;
    restored?: boolean;
  };
}

export interface CouncilState {
  id: string;
  topic: string;
  phase: 'propose' | 'critique' | 'synthesize' | 'done' | 'requires_model';
  enable_critique: boolean;
  entries: CouncilEntry[];
  synthesis: string;
  synthesizer_name: string;
  live_count: number;
  /** Track 1A honest-state contract: true when no chat model is configured. */
  requires_model?: boolean;
  model_error?: string;
  turns?: number;
  consensus?: number;
  privacy_summary: {
    mode: PrivacyMode;
    total_masked: number;
    blocked: number;
  };
  ts: number;
}

export interface PublicConfig {
  chat: {
    provider_type: 'openai' | 'anthropic';
    base_url: string;
    has_api_key: boolean;
    api_key_preview: string;
    model: string;
    context_window: number;
    temperature: number;
    max_turns: number;
  };
  image: {
    use_chat_credentials: boolean;
    base_url: string;
    has_api_key: boolean;
    api_key_preview: string;
    model: string;
    default_size: string;
    default_count: number;
  };
  model_pool?: ModelProfilePublic[];
  cli_agents?: CliAgentPublic[];
  tool_model?: ToolModelSettings;
  vendor_presets?: VendorPreset[];
  privacy?: PrivacySettings;
  default_workspace: string;
  extra_skill_dirs: string[];
  disabled_skills: string[];
  theme: 'dark' | 'light' | 'system';
  locale: 'zh-CN' | 'en-US';
  appearance?: AppearanceSettings;
}

export interface ConfigPatchPayload {
  chat?: Partial<{
    provider_type: 'openai' | 'anthropic';
    base_url: string;
    api_key: string;
    model: string;
    context_window: number;
    temperature: number;
    max_turns: number;
  }>;
  image?: Partial<{
    use_chat_credentials: boolean;
    base_url: string;
    api_key: string;
    model: string;
    default_size: string;
    default_count: number;
  }>;
  appearance?: Partial<AppearanceSettings>;
  model_pool?: ModelProfileInput[];
  cli_agents?: CliAgentInput[];
  tool_model?: Partial<ToolModelSettings>;
  privacy?: Partial<PrivacySettings>;
  default_workspace?: string;
  theme?: 'dark' | 'light' | 'system';
  locale?: 'zh-CN' | 'en-US';
}

export interface ProjectItem {
  id: string;
  name: string;
  cwd: string;
  description: string;
  created_at: number;
}

export interface ConversationItem {
  id: string;
  project_id: string;
  title: string;
  workspace_mode: string;
  workflow_mode: string;
  execution_style: 'auto' | 'discuss' | 'task' | 'loop';
  topology: 'single' | 'master_worker' | 'novix_5_agent';
  compute_target: 'cpu' | 'gpu';
  model: string;
  cwd: string;
  status: string;
  running?: boolean;
  running_since?: number | null;
  needs_input?: boolean;
  pending_approvals?: number;
  metadata?: Record<string, unknown>;
  created_at: number;
  updated_at: number;
}

export interface LiteratureResult {
  query: string;
  counts: Record<string, number>;
  errors: Record<string, string>;
  retrieved: string;
  from_year?: number;
  folder?: string;
  papers: {
    number: number;
    title: string;
    sources: string[];
    authors: string[];
    year?: number;
    doi: string;
    url: string;
    venue: string;
    abstract: string;
  }[];
}

export interface AgentPlanTodo {
  id: string;
  task: string;
  status: 'pending' | 'in_progress' | 'done' | 'blocked';
}

export interface MessagePart {
  citations?: StructuredCitation[];
  summary?: string;
  evidence_id?: string;
  seconds?: number;
  preview?: string;
  result?: LiteratureResult;
  id: string;
  type:
    | 'reasoning'
    | 'tool'
    | 'text'
    | 'agent_stage'
    | 'artifact'
    | 'sources'
    | 'research_progress'
    | 'parallel_task'
    | 'council'
    | 'cli_run'
    | 'agent_plan';
  council?: CouncilState;
  todos?: AgentPlanTodo[];
  diff?: string;
  agent_id?: string;
  kind?: string;
  model?: string;
  effort?: string;
  permission_mode?: string;
  cwd?: string;
  command?: string;
  exit_code?: number | null;
  elapsed_ms?: number;
  worktree_path?: string;
  privacy?: { mode?: string; total_masked?: number; is_local?: boolean; restored?: boolean };
  text?: string;
  stage?: string | null;
  name?: string;
  input?: Record<string, unknown>;
  output?: string;
  status?: string;
  error?: boolean;
  agent?: string;
  label?: string;
  path?: string;
  preview_kind?: string;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  parts: MessagePart[];
  metadata: Record<string, unknown>;
  created_at: number;
}

export type SseEventFrame =
  | {
      t: 'snapshot';
      conversationId: string;
      running: boolean;
      runId: string | null;
      messageId: string | null;
      parts: MessagePart[];
      ts: number;
    }
  | {
      t: 'run-started';
      conversationId: string;
      runId: string;
      messageId: string;
      ts: number;
    }
  | {
      t: 'part';
      conversationId: string;
      runId: string;
      messageId: string;
      part: MessagePart;
      ts: number;
    }
  | {
      t: 'done';
      conversationId: string;
      runId: string;
      status: string;
      message: MessageItem | null;
      error: string | null;
      ts: number;
    };

export interface WorkspaceFileItem {
  name: string;
  path: string;
  is_dir: boolean;
  size: number;
  mtime: number;
  preview_kind: string;
  mime?: string;
}

export interface WorkspaceFileContent {
  name: string;
  path: string;
  size: number;
  mtime: number;
  preview_kind: string;
  mime: string;
  content?: string;
  truncated?: boolean;
}

export interface PptxPreviewData {
  width: number;
  height: number;
  slide_count: number;
  slides: { index: number; svg: string; notes: string }[];
}

export interface VolumeMetadata {
  filename: string;
  format: string;
  modality: string;
  study_description?: string;
  shape: [number, number, number];
  original_shape: number[];
  downsample?: number[];
  voxel_spacing: [number, number, number];
  units: string;
  min: number;
  max: number;
  p1: number;
  p99: number;
  default_window: number;
  default_level: number;
}

export interface VolumeDataResponse {
  metadata: VolumeMetadata;
  encoding: string;
  data_b64: string;
}

export interface ArraySummary {
  shape: number[];
  dtype: string;
  size: number;
  min?: number;
  max?: number;
  mean?: number;
  std?: number;
}

export interface ArrayInfoResponse {
  format: 'NPY' | 'NPZ';
  keys?: string[];
  arrays?: Record<string, ArraySummary>;
  summary?: ArraySummary;
}

export interface SeedSampleItem {
  path: string;
  name: string;
  preview_kind: string;
}

export type TerminalClientMessage =
  | { type: 'exec'; command: string }
  | { type: 'interrupt' };

export type TerminalServerMessage =
  | { type: 'output'; data: string }
  | { type: 'clear' }
  | { type: 'prompt'; cwd: string }
  | { type: 'done'; exit_code: number; cwd: string };

export interface WatchScheduleConfig {
  enabled: boolean;
  mode: 'local' | 'literature' | 'model';
  minutes: number;
  daily: number;
  query: string;
  sources: string[];
  autostart: boolean;
  calls: number;
  parallel: boolean;
  min_interval: number;
  recover: boolean;
  compact_doi: boolean;
  auto_fulltext?: boolean;
  audit_next?: boolean;
}

export interface WatchWakeEvent {
  kind: 'sleep' | 'delay';
  utc: number;
  interval: number;
  suspended: number;
  checked: boolean;
}

export interface WatchHistoryEntry {
  time: number;
  mode: WatchScheduleConfig['mode'];
  added: number;
  cid: string;
  error: string;
  status?: string;
  notice?: string;
  resumed_at?: number;
}

export interface WatchStatus {
  wake?: WatchWakeEvent;
  config: WatchScheduleConfig;
  next_at: number;
  last_at: number;
  runs: number;
  busy: boolean;
  active_cid: string;
  failures: number;
  local_doi: boolean;
  resume_at: number;
  history: WatchHistoryEntry[];
}

export interface DayTestStatus {
  status: 'running' | 'stale' | 'failed' | 'passed' | 'stopped';
  elapsed: number;
  updated: number;
  max_gap: number;
  cycles: number;
  stopped?: boolean;
  awake?: number | null;
  online: number;
  offline: number;
  errors: number;
  audit: number;
  earliest_end: number;
}

export interface ExplorationProfile {
  topics: string[];
  links: string[];
  notes: string;
  auto_followup?: boolean;
}

export interface ExplorationBranch {
  id: string;
  parent: string;
  title: string;
  task: string;
  criteria: string;
  origin: string;
  dismissed: boolean;
  files: string[];
  file_cid: string;
  reference?: string;
  run?: {
    status: string;
    cid: string;
    summary: string;
    rounds?: number;
    evidence_count?: number;
  };
}

export interface ExplorationSpace {
  profile: ExplorationProfile;
  nodes: ExplorationBranch[];
  revision: number;
  /** Track 1A honest-state contract: true when no chat model is configured. */
  requires_model?: boolean;
  model_error?: string;
  suggestions?: string[];
}

export interface ExplorationChangePayload {
  revision: number;
  action: 'save' | 'grow' | 'model' | 'dismiss' | 'restore';
  profile?: ExplorationProfile;
  node_id?: string;
  cid?: string;
  files?: string[];
  model?: string;
}

export interface SkillItem {
  slug: string;
  name: string;
  description: string;
  source: 'builtin' | 'mounted';
  directory: string;
  enabled: boolean;
  reference_count: number;
  files: string[];
  body?: string;
}

export interface SkillImportPreview {
  preview_id: string;
  source: string;
  total: number;
  installable: number;
  skipped: number;
  skills: {
    slug: string;
    name: string;
    description: string;
    file_count?: number;
    status: 'installable' | 'exists' | 'invalid' | 'duplicate';
    reason: string;
  }[];
}

export interface ImageTemplate {
  id: string;
  title: string;
  category: string;
  prompt: string;
}

export interface ImageJob {
  id: string;
  prompt: string;
  model: string;
  size: string;
  count: number;
  kind: 'raster' | 'vector';
  status: 'pending' | 'running' | 'completed' | 'error' | 'interrupted';
  reference_file?: string | null;
  result_files: string[];
  error?: string | null;
  metadata?: Record<string, unknown>;
  created_at: number;
  updated_at: number;
}

export interface VenueItem {
  id: string;
  short_name: string;
  name: string;
  discipline: string;
  deadline_iso: string;
  deadline_label: string;
  template_format: string;
  columns?: number;
  page_limit?: string;
  url: string;
  notes: string;
  days_left?: number | null;
}

export interface PaperSubfigure {
  panel: string;
  title: string;
  finding: string;
}

export interface PaperCsvColumnSummary {
  name: string;
  numeric: boolean;
  n: number;
  min?: number;
  median?: number;
  mean?: number;
  std?: number;
  max?: number;
  categories?: string[];
}

export interface PaperDataSummary {
  file_name?: string;
  row_count?: number;
  columns?: PaperCsvColumnSummary[];
  sample_rows?: Record<string, string>[];
  ground_truth_numbers?: number[];
}

export interface PaperVisionAnalysis {
  mode?: string;
  model?: string;
  chart_type?: string;
  axes_and_units?: string[];
  panels?: PaperSubfigure[];
  key_trends?: string[];
  quantitative_findings?: string[];
  suggested_caption?: string;
  quality_warnings?: string[];
  note?: string;
  privacy_report?: { mode?: string; is_local?: boolean; total_masked?: number };
}

export interface PaperFigure {
  id: string;
  paper_id: string;
  order_index: number;
  label: string;
  title: string;
  file_path: string;
  preview_path: string;
  file_kind: string;
  width_px: number;
  height_px: number;
  dpi: number;
  layout_span: 'single' | 'double';
  width_spec: string;
  subfigures: PaperSubfigure[];
  caption: string;
  key_findings: string[];
  data_file_path: string;
  data_summary: PaperDataSummary;
  vision_analysis: PaperVisionAnalysis;
  latex_snippet?: string;
  created_at: number;
  updated_at: number;
}

export interface PaperDeterministicAudit {
  readiness_score: number;
  ground_truth_count: number;
  dangling_fig_refs: string[];
  unreferenced_figs: string[];
  unplaced_figs: string[];
  missing_include_files: string[];
  dangling_cites: string[];
  missing_sections: string[];
  layout_issues: { severity: string; code: string; figure: string; message: string }[];
  ungrounded_numbers: { line: number; value: string; excerpt: string; reason: string }[];
  numeric_alerts?: { line?: number; value?: string; excerpt?: string; reason?: string; message?: string }[];
  stat_sanity_issues: { severity: string; code: string; line: number; value: string; excerpt: string; message: string }[];
}

export interface PaperBibImportLibraryResponse {
  ok: boolean;
  imported: number;
  total_entries: number;
  references_bib: string;
  bib_keys: string[];
  paper?: PaperProject;
  message?: string;
}

export interface PaperReviewReport {
  deterministic?: PaperDeterministicAudit;
  peer_review?: {
    mode: string;
    reviewer_model: string;
    verdict: string;
    scores: Record<string, number>;
    summary: string;
    major_issues: string[];
    minor_issues: string[];
    revision_checklist: string[];
    privacy_report?: Record<string, unknown>;
  };
}

export interface BibVerificationEntry {
  key: string;
  status: 'verified' | 'mismatch' | 'retracted' | 'fabricated';
  title: string;
  year: string;
  doi: string;
  source: string;
  similarity: number;
  issues: string[];
  matched?: {
    source: string;
    title: string;
    authors: string[];
    year: string;
    venue: string;
    doi: string;
    retracted: boolean;
  } | null;
  fixed_bibtex: string;
}

export interface BibVerificationReport {
  counts?: {
    total: number;
    verified: number;
    mismatch: number;
    retracted: number;
    fabricated: number;
  };
  entries?: BibVerificationEntry[];
  cited_keys?: string[];
  missing_in_bib?: string[];
  unused_in_tex?: string[];
}

export interface PaperProject {
  id: string;
  project_id: string;
  title: string;
  venue_id: string;
  authors: string;
  abstract_notes: string;
  action: 'draft' | 'adapt';
  two_column: boolean;
  manuscript_tex: string;
  references_bib: string;
  sections: Record<string, unknown>;
  review_report: PaperReviewReport;
  bib_report: BibVerificationReport;
  linked_conversation_id: string;
  cwd: string;
  figure_count?: number;
  figures?: PaperFigure[];
  created_at: number;
  updated_at: number;
}

export interface PaperBibSearchHit {
  title: string;
  authors: string[];
  year?: number | string;
  venue?: string;
  doi?: string;
  cite_key: string;
  bibtex: string;
}

export interface PaperCompileResult {
  compiled: boolean;
  compiler: string;
  exit_code?: number;
  message: string;
  errors: string[];
  warnings: string[];
  pdf_available: boolean;
}

export type BrainstormLens = 'multi_angle' | 'cross_domain' | 'first_principles' | 'contrarian' | 'bottleneck';

export interface BrainstormDirection {
  id: string;
  letter: string;
  title: string;
  angle: string;
  hypothesis: string;
  method: string;
  literature_gap: string;
  critique: string;
  next_step: string;
  novelty: number;
  feasibility: number;
  impact: number;
  elo: number;
  evolved_from: string[];
}

export interface BrainstormPaper {
  number: number;
  title: string;
  year?: number | null;
  venue: string;
  authors: string[];
  doi: string;
  url: string;
  sources: string[];
  abstract: string;
}

export interface BrainstormMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  section?: string;
  roundtable?: CouncilState;
  ts: number;
}

export interface BrainstormSession {
  id: string;
  project_id: string;
  title: string;
  topic: string;
  discipline: string;
  lens: BrainstormLens;
  stage: 'diverge' | 'critique' | 'evolve' | 'commit' | 'requires_model';
  /** Track 1A honest-state contract: true when no chat model is configured. */
  requires_model?: boolean;
  model_error?: string;
  selected_direction_id: string;
  directions: BrainstormDirection[];
  literature: BrainstormPaper[];
  messages: BrainstormMessage[];
  document_md: string;
  created_at: number;
  updated_at: number;
}

// ---- Round 4: Project-Level Research Pipeline & Continuous Knowledge Metabolism ----

export type KnowledgeCardType =
  | 'verified_finding'
  | 'literature_evidence'
  | 'failure_lesson'
  | 'method_decision';

export type KnowledgeCardStatus = 'active' | 'candidate' | 'rejected' | 'superseded' | 'deprecated';

export type KnowledgeReviewState = 'pending' | 'confirmed' | 'rejected' | 'not_required';

export type PipelineStageStatus = 'not_started' | 'in_progress' | 'completed' | 'blocked';

export interface KnowledgeReviewHistoryItem {
  decision: 'confirm' | 'reject';
  reason: string;
  evidence_note?: string;
  actor: string;
  source: string;
  prev_status: string;
  next_status: string;
  ts: number;
}

export interface KnowledgeSourceNav {
  can_jump: boolean;
  kind: 'conversation' | 'brainstorm' | 'paper' | 'mission' | 'none';
  target_id: string;
  paper_tab?: 'setup' | 'figures' | 'write' | 'audit';
  label: string;
  reason: string;
}

export interface KnowledgeAllowedActions {
  can_confirm: boolean;
  can_reject: boolean;
  can_archive: boolean;
  can_restore: boolean;
  can_pin: boolean;
  can_edit_type_to_finding: boolean;
}

export interface KnowledgeCard {
  id: string;
  project_id: string;
  card_type: KnowledgeCardType;
  title: string;
  summary: string;
  evidence: string;
  avoid_rule: string;
  doi_or_ref: string;
  source_type: string;
  source_id: string;
  source_label: string;
  confidence: number;
  status: KnowledgeCardStatus;
  pinned: boolean;
  tags: string[];
  metrics: number[];
  fingerprint: string;
  superseded_by: string;
  verification_source?: string;
  verification_source_label?: string;
  review_state?: KnowledgeReviewState;
  reviewed_by?: string;
  reviewed_at?: number;
  review_note?: string;
  review_history?: KnowledgeReviewHistoryItem[];
  revision?: number;
  source_nav?: KnowledgeSourceNav;
  allowed_actions?: KnowledgeAllowedActions;
  created_at: number;
  updated_at: number;
}

export interface PipelineStageArtifact {
  id: string;
  title: string;
  meta: string;
  kind: 'brainstorm' | 'knowledge' | 'conversation' | 'figure' | 'paper' | 'check';
  paper_id?: string;
}

export interface PipelineStage {
  id: 'ideation' | 'literature' | 'experiments' | 'figures' | 'manuscript' | 'submission';
  order: string;
  title: string;
  subtitle: string;
  target_view: AppView;
  auto_status: PipelineStageStatus;
  manual_status: string;
  status: PipelineStageStatus;
  note: string;
  metric_label: string;
  summary: string;
  artifacts: PipelineStageArtifact[];
}

export interface SubmissionCheckItem {
  id: string;
  title: string;
  detail: string;
  auto_verified: boolean;
  manual_override?: boolean;
  checked: boolean;
  note: string;
}

export interface KnowledgeContextPreview {
  project_id: string;
  target: 'chat' | 'brainstorm' | 'paper';
  auto_inject_knowledge: boolean;
  max_chars: number;
  char_count: number;
  candidate_count?: number;
  rejected_count?: number;
  context: string;
}

export interface ProjectKnowledgeSummary {
  active_total: number;
  candidate_total?: number;
  rejected_total?: number;
  archived_total: number;
  verified_finding: number;
  literature_evidence: number;
  failure_lesson: number;
  method_decision: number;
  pinned: number;
}

export interface ProjectPipelineState {
  project: ProjectItem;
  goal: string;
  target_venue_id: string;
  target_venue: VenueItem | null;
  auto_inject_knowledge: boolean;
  last_metabolized_at: number;
  overall_progress: number;
  stages: PipelineStage[];
  checklist: SubmissionCheckItem[];
  knowledge_summary: ProjectKnowledgeSummary;
  knowledge_cards: KnowledgeCard[];
}

export interface KnowledgeMetabolizeStats {
  project_id?: string;
  created: number;
  updated: number;
  total_active?: number;
  total_candidates?: number;
  distilled_mode?: 'llm_hybrid' | 'deterministic_only' | 'deterministic_fallback';
  model?: string;
  new_syntheses?: number;
  superseded_ids?: string[];
  suggested_superseded_ids?: string[];
  note?: string;
}

// ---- Round 5A: Scientific Harness Primitives ----

export type ReferenceKind =
  | 'library_paper'
  | 'hypothesis'
  | 'knowledge'
  | 'file'
  | 'paper'
  | 'figure'
  | 'brainstorm'
  | 'thread'
  | 'cli'
  | 'skill'
  | 'mission'
  | 'plan';

export interface ReferenceItem {
  uri: string;
  kind: ReferenceKind;
  label: string;
  subtitle: string;
  badge: string;
  pinned?: boolean;
}

export interface PendingApprovalItem {
  part_id: string;
  tool: string;
  command: string;
  label: string;
}

export interface DispatchThreadItem {
  conversation_id: string;
  title: string;
  project_id: string;
  project_name: string;
  runtime_kind: string;
  agent_label: string;
  model: string;
  elapsed_s?: number;
  status: string;
  approvals?: PendingApprovalItem[];
  preview?: string;
  steer_count?: number;
  pinned?: boolean;
  favorite?: boolean;
  updated_at: number;
}

export interface DispatchSnapshot {
  counts: {
    needs_input: number;
    working: number;
    recent_done: number;
    ready_cli: number;
  };
  needs_input: DispatchThreadItem[];
  working: DispatchThreadItem[];
  recent_done: DispatchThreadItem[];
  ready_cli_agents: {
    id: string;
    name: string;
    kind: string;
    detected: boolean;
    version: string;
    default_model: string;
  }[];
  ts: number;
}

export interface ContextUsageInfo {
  conversation_id: string;
  used_tokens: number;
  context_window: number;
  ratio: number;
  percent: number;
  message_count: number;
  system_and_memory_tokens: number;
  conversation_tokens: number;
  tool_tokens: number;
  auto_inject_knowledge: boolean;
  active_knowledge_cards: number;
  isolated?: boolean;
  suggest_compact: boolean;
}

export interface SideChatReply {
  answer: string;
  model: string;
  used_model: boolean;
  privacy_report?: Record<string, unknown>;
}

export interface WorkspaceChangesResponse {
  mode: 'git' | 'workspace_files';
  branch: string;
  files: { path: string; status: string; size: number; mtime: number }[];
  diff: string;
}

// ---- Round 5B: Lead Orchestrator, Blind-Review Isolation, Research Board & Handoff ----

export interface LeadChildItem {
  conversation_id: string;
  title: string;
  role_label: string;
  isolated: boolean;
  runtime_kind: string;
  engine_id: string;
  agent_label: string;
  state: 'needs_you' | 'working' | 'finished';
  status: string;
  elapsed_s: number;
  approvals: PendingApprovalItem[];
  last_summary: string;
  updated_at: number;
}

export interface LeadStatusResponse {
  lead_id: string;
  is_lead: boolean;
  lead_goal: string;
  counts: {
    total: number;
    needs_you: number;
    working: number;
    finished: number;
  };
  children: LeadChildItem[];
  report_markdown: string;
}

export interface HandoffResponse {
  conversation: ConversationItem;
  handoff_prompt: string;
  target_label: string;
  run_id: string | null;
}

export type BoardColumnStatus = 'todo' | 'doing' | 'review' | 'done';
export type BoardCardSourceKind = 'plan_block' | 'manual' | 'gathered_thread';
export type BoardCardSourceState =
  | 'synced'
  | 'stale_version'
  | 'missing_plan'
  | 'missing_block'
  | 'cross_project_mismatch'
  | 'manual';
export type BoardCardExecutionState =
  | 'running'
  | 'waiting_deps'
  | 'waiting_review'
  | 'retryable'
  | 'stopped'
  | 'ready'
  | 'passed'
  | 'done_manual';

export interface BoardCardDepItem {
  id: string;
  title: string;
  status: string;
  passed: boolean;
}

export interface BoardConcurrencyInfo {
  project_id: string;
  max_parallel: number;
  active_count: number;
  available_slots: number;
  scope_note: string;
}

export interface BoardCardItem {
  id: string;
  board_id: string;
  title: string;
  brief: string;
  column_status: BoardColumnStatus;
  runtime_kind: 'native' | 'cli';
  engine_id: string;
  model: string;
  effort: 'low' | 'medium' | 'high' | 'max';
  isolated: boolean;
  conversation_id: string;
  last_summary: string;
  order_index: number;
  source_kind?: BoardCardSourceKind;
  source_label?: string;
  source_state?: BoardCardSourceState;
  plan_id?: string;
  plan_block_id?: string;
  plan_version?: number;
  plan_title?: string;
  plan_current_version?: number;
  depends_on?: string[];
  depends_on_items?: BoardCardDepItem[];
  requires_review?: boolean;
  is_plan_verified?: boolean;
  execution_state?: BoardCardExecutionState;
  can_run?: boolean;
  run_disabled_reason?: string;
  can_review?: boolean;
  review_disabled_reason?: string;
  can_move_manually?: boolean;
  review_cycles?: number;
  max_review_cycles?: number;
  review_notes?: string;
  last_run_status?: string;
  last_run_error?: string;
  next_step?: string;
  revision?: number;
  created_at: number;
  updated_at: number;
  running?: boolean;
  needs_input?: boolean;
  approvals?: PendingApprovalItem[];
  elapsed_s?: number;
  conversation_title?: string;
  agent_label?: string;
}

export interface ResearchBoardItem {
  id: string;
  project_id: string;
  title: string;
  description: string;
  auto_run: boolean;
  max_parallel: number;
  default_runtime_kind: 'native' | 'cli';
  default_engine_id: string;
  source_plan_id?: string;
  source_plan_version?: number;
  ready_count?: number;
  concurrency?: BoardConcurrencyInfo;
  created_at: number;
  updated_at: number;
  cards: BoardCardItem[];
  counts: Record<BoardColumnStatus, number>;
}

export interface ReadyPreviewCard {
  card_id: string;
  title: string;
  source_kind: BoardCardSourceKind;
  source_label: string;
  isolated: boolean;
  agent_label: string;
  execution_state: BoardCardExecutionState;
  plan_id: string;
  plan_block_id: string;
  plan_version: number;
  reason?: string;
}

export interface ReadyPreviewResponse {
  board_id: string;
  project_id: string;
  max_parallel: number;
  active_count: number;
  available_slots: number;
  planned_cards: ReadyPreviewCard[];
  planned_card_ids: string[];
  deferred_cards: ReadyPreviewCard[];
  skipped_cards: ReadyPreviewCard[];
  scope_note: string;
}

export interface RunReadyResponse {
  started: { ok: boolean; card_id: string; title: string; run_id: string | null; conversation_id: string }[];
  failed: { ok: boolean; card_id: string; title: string; error: string }[];
  deferred: { card_id: string; title: string; reason: string }[];
  skipped: { card_id: string; title: string; reason: string }[];
  board: ResearchBoardItem;
  concurrency: BoardConcurrencyInfo;
}

// ---- Round 5C: Scientific Missions & Plan Weave ----

export interface SprintCriterion {
  id: string;
  label: string;
  check: string;
  threshold: string;
  required: boolean;
}

export interface SprintContract {
  id: string;
  sprint_id: string;
  version: number;
  revision?: number;
  contract_hash?: string;
  criteria: SprintCriterion[];
  negotiation_log: { ts: number; actor: string; note: string }[];
  status: 'draft' | 'agreed' | 'revised';
  created_at: number;
  updated_at: number;
}

export type SprintAttemptStatus =
  | 'launching'
  | 'running'
  | 'completed'
  | 'failed'
  | 'stopped'
  | 'needs_api_key'
  | 'interrupted'
  | 'missing_record'
  | 'launch_failed';

export interface SprintAttempt {
  id: string;
  project_id: string;
  mission_id: string;
  sprint_id: string;
  attempt_number: number;
  contract_id: string;
  contract_version: number;
  contract_revision: number;
  contract_hash: string;
  contract_snapshot?: {
    id?: string;
    version?: number;
    revision?: number;
    contract_hash?: string;
    status?: string;
    criteria?: SprintCriterion[];
    updated_at?: number;
  };
  conversation_id: string;
  run_id: string;
  user_message_id: string;
  assistant_message_id: string;
  status: SprintAttemptStatus;
  error_detail: string;
  result_summary: string;
  artifacts: string[];
  extra_instruction: string;
  started_at: number;
  finished_at: number;
  created_at: number;
  updated_at: number;
  contract_matches_current?: boolean;
  evaluation_count?: number;
  latest_evaluation_id?: string;
  latest_evaluator_mode?: string;
  latest_evaluation_passed?: boolean;
  latest_evaluation_score?: number | null;
  is_passed_attempt?: boolean;
}

export interface SprintGradeItem {
  criterion_id: string;
  label: string;
  score: number;
  passed: boolean;
  required: boolean;
  evidence: string;
  critique: string;
}

export interface SprintEvaluation {
  id: string;
  sprint_id: string;
  contract_id: string;
  attempt_number: number;
  attempt_id?: string;
  contract_version?: number;
  contract_revision?: number;
  contract_hash?: string;
  generator_conversation_id: string;
  evaluator_conversation_id: string;
  run_id?: string;
  assistant_message_id?: string;
  artifacts?: string[];
  grades: SprintGradeItem[];
  overall_score: number;
  overall_passed: boolean;
  feedback_summary: string;
  evaluator_mode: string;
  created_at: number;
}

export type MissionSprintStatus =
  | 'pending'
  | 'contract_draft'
  | 'running'
  | 'evaluating'
  | 'needs_rework'
  | 'failed'
  | 'passed';

export interface MissionSprint {
  id: string;
  mission_id: string;
  sprint_number: number;
  title: string;
  description: string;
  status: MissionSprintStatus;
  generator_conversation_id: string;
  evaluator_conversation_id: string;
  attempt_count: number;
  max_attempts: number;
  latest_attempt_id?: string;
  passed_attempt_id?: string;
  passed_evaluation_id?: string;
  passed_contract_hash?: string;
  passed_attempt_number?: number | null;
  contracts: SprintContract[];
  active_contract: SprintContract | null;
  attempts?: SprintAttempt[];
  latest_attempt?: SprintAttempt | null;
  legacy_unbound?: boolean;
  contract_stale?: boolean;
  evaluations: SprintEvaluation[];
  latest_evaluation: SprintEvaluation | null;
  generator_running?: boolean;
  generator_elapsed_s?: number;
  generator_preview?: string;
  workspace_files?: string[];
  can_auto_evaluate?: boolean;
  auto_evaluate_disabled_reason?: string;
  can_manual_verdict?: boolean;
  created_at: number;
  updated_at: number;
}

export interface ResearchMission {
  id: string;
  project_id: string;
  title: string;
  objective: string;
  status: 'active' | 'completed' | 'paused';
  generator_runtime_kind: 'native' | 'cli';
  generator_engine_id: string;
  evaluator_runtime_kind: 'native' | 'cli';
  evaluator_engine_id: string;
  shared_summary: string;
  sprints: MissionSprint[];
  progress: { total: number; passed: number; percent: number };
  created_at: number;
  updated_at: number;
}

export interface PlanAnnotation {
  id: string;
  line_number: number;
  quote: string;
  comment: string;
  severity: 'must_fix' | 'suggestion' | 'question';
  author: string;
  status: 'open' | 'resolved';
  created_at: number;
}

export interface PlanBlock {
  id: string;
  kind: 'implementation' | 'review';
  title: string;
  brief: string;
  depends_on: string[];
  acceptance_criteria: string[];
  runtime_kind: 'native' | 'cli';
  engine_id: string;
  status: 'pending' | 'ready' | 'running' | 'in_review' | 'rework' | 'passed' | 'blocked';
  conversation_id: string;
  review_cycles: number;
  max_review_cycles: number;
  result_summary: string;
  review_notes: string;
  running?: boolean;
  deps_satisfied?: boolean;
}

export interface ResearchPlan {
  id: string;
  project_id: string;
  conversation_id: string;
  title: string;
  goal: string;
  status: 'draft' | 'in_review' | 'approved' | 'executing' | 'completed' | 'archived';
  version: number;
  plan_md: string;
  blocks: PlanBlock[];
  annotations: PlanAnnotation[];
  revisions: { version: number; ts: number; summary: string; addressed_count?: number; used_model?: boolean }[];
  disk_dir: string;
  stats: {
    total_blocks: number;
    passed_blocks: number;
    open_annotations: number;
    total_annotations: number;
  };
  created_at: number;
  updated_at: number;
}

// ---- Round 5D: Harness Infrastructure (MCP, Tool Model, Usage, Write-Only Secrets, Lifecycle Hooks) ----

export interface ToolModelSettings {
  enabled: boolean;
  profile_id: string;
  use_for_titles: boolean;
  use_for_knowledge_distill: boolean;
  use_for_side_chat: boolean;
  use_for_plan_revise: boolean;
}

export interface McpToolSchema {
  name: string;
  description: string;
  inputSchema?: Record<string, unknown>;
}

export interface McpServerItem {
  id: string;
  name: string;
  description: string;
  transport: 'stdio' | 'http' | 'sse';
  command: string;
  args: string[];
  url: string;
  headers: Record<string, string>;
  env: Record<string, string>;
  enabled: boolean;
  status: string;
  tools: McpToolSchema[];
  last_error: string;
  last_connected_at: number;
  created_at: number;
  updated_at: number;
}

export interface McpPresetItem {
  id: string;
  name: string;
  description: string;
  transport: 'stdio' | 'http' | 'sse';
  command: string;
  args: string[];
  url: string;
}

export interface SecretMetaItem {
  name: string;
  note: string;
  inject_env: boolean;
  scope: 'all' | 'mcp' | 'hooks' | 'tools';
  value_length: number;
  created_at: number;
  updated_at: number;
}

export interface UsageDashboardData {
  days: number;
  summary: {
    calls: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    estimated_cost_usd: number;
    local_calls: number;
    shield_masked_total: number;
  };
  by_model: {
    model: string;
    source: string;
    calls: number;
    total_tokens: number;
    estimated_cost_usd: number;
    is_local: boolean;
  }[];
  by_purpose: {
    purpose: string;
    calls: number;
    total_tokens: number;
    estimated_cost_usd: number;
  }[];
  daily: {
    day: string;
    calls: number;
    total_tokens: number;
    estimated_cost_usd: number;
  }[];
  recent: {
    id: string;
    source: string;
    model: string;
    purpose: string;
    total_tokens: number;
    estimated_cost_usd: number;
    masked_count: number;
    is_local: boolean;
    created_at: number;
  }[];
}

export interface LifecycleHookItem {
  id: string;
  name: string;
  event: 'pre_turn' | 'post_turn' | 'pre_tool' | 'post_tool' | 'post_sprint_pass';
  command: string;
  matcher: string;
  timeout_sec: number;
  enabled: boolean;
  fail_open: boolean;
  last_status: string;
  last_output: string;
  last_run_at: number;
  created_at: number;
  updated_at: number;
}

export interface HookEventMeta {
  id: LifecycleHookItem['event'];
  label: string;
  desc: string;
}

// ---- Batch D: Literature Replication Traceability, Comparison & Offline Audit Pack ----

export interface ReplicationCacheStatus {
  available: boolean;
  state: 'ready' | 'missing' | 'corrupted';
  cache_origin?: 'user_data_dir' | 'dev_readonly' | 'none';
  reason: string;
  case_id: string;
  paper_label: string;
  data_label: string;
  paper_official_url?: string;
  data_official_url?: string;
  pdf_sha256_expected: string;
  csv_sha256_expected: string;
  files: { name: string; exists: boolean; bytes: number; sha256_match: boolean }[];
}

export type ReplicationVerdictStatus =
  | 'passed_exact'
  | 'discrepancy_rounding_explained'
  | 'blocked'
  | 'read_only'
  | 'baseline_only'
  | 'failed'
  | 'stopped'
  | 'partial';

export interface ReplicationEvidenceExcerpt {
  page: number;
  offset: number;
  exact_match: boolean;
  snippet: string;
}

export interface ReplicationAuditRecord {
  schema_version: string;
  run_meta: {
    run_id: string;
    project_id: string;
    conversation_id: string;
    assistant_message_id: string;
    source_run_id: string;
    created_at: number;
    status: string;
    outcome: string;
    verdict_status: ReplicationVerdictStatus;
    verdict_label: string;
    offline_cache: boolean;
    legacy: boolean;
    model_participation: string;
    evidence_locator: string;
    routes: string[];
    error: string;
  };
  paper_target: {
    paper_identifier: string;
    paper_sha256: string;
    pages_total: number;
    characters_extracted: number;
    empty_pages: number[];
    ocr_pages: number[];
    query: string;
    target_value: string;
    target_numeric: number | null;
    precision_digits: number;
    unit: string;
    anchored: boolean;
    anchor_pages: number[];
    named_anchors: Record<string, number>;
    evidence_excerpts: ReplicationEvidenceExcerpt[];
  };
  inputs_and_method: {
    request_method: string;
    effective_method: string;
    metric_definition: string;
    metric_description: string;
    columns: string[];
    group_column: string;
    delimiter: string;
    missing_policy: string;
    missing_policy_label: string;
    missing_tokens: string[];
    sensitivity_enabled: boolean;
    sensitivity_policy_label: string;
    data_label: string;
    data_sha256: string;
    input_summary: {
      rows_total: number;
      used_rows: number;
      dropped_rows: number;
      cells_total: number;
      missing_cells: number;
    };
  };
  primary_calculation: {
    algorithm: string;
    value: number;
    used_rows: number;
    components: number[];
    rounded_direct: number | null;
    rounded_by_parts: number | null;
  } | null;
  independent_check: {
    algorithm: string;
    value: number;
    used_rows: number;
    components: number[];
    methods_agree: boolean;
    method_difference: number | null;
    precision_audit: {
      direct: string[];
      by_parts: string[];
      direct_match: boolean;
      parts_match: boolean;
      stable: boolean;
    } | null;
    row_audit: {
      checked: boolean;
      n?: number;
      consistent: boolean;
      value?: number;
      delta_from_primary?: number;
      unavailable?: boolean;
    } | null;
  } | null;
  comparison_summary: {
    delta_unrounded: number | null;
    matches_printed_direct: boolean;
    separate_rounding_matches: boolean;
    accepted_by_gate: boolean;
    discrepancy_explanation: string;
    remaining_gaps: string[];
  };
  extra_analyses: {
    grouped_correlations?: {
      scope: string;
      label: string;
      group_column: string;
      overall_r: number;
      check_overall_r: number;
      sign_reversal: boolean;
      groups: { name: string; n: number; value: number }[];
      note: string;
    };
    sensitivity_all_complete?: {
      scope: string;
      label: string;
      n: number;
      value?: number;
      check_value?: number;
      delta_from_primary?: number | null;
      unavailable?: boolean;
      note: string;
    };
  };
  environment: {
    python_version: string;
    numpy_version: string;
    pypdf_version: string;
    platform_system: string;
    offline_mode: boolean;
    execution_engine: string;
  };
  limitations: string[];
  artifacts_manifest: { name: string; role: string; bytes: number; sha256: string }[];
}

export interface RunDiagnosisStep {
  label: string;
  action_type: 'open_evidence' | 'open_settings' | 'open_custom_lab' | 'open_conversation' | 'switch_compare';
  target?: string;
}

export interface RunDiagnosis {
  code: string;
  category_label: string;
  severity: 'ok' | 'warning' | 'error' | 'info';
  domain: 'program_stop' | 'scientific_evidence' | 'user_action' | 'runtime_config' | 'model_protocol' | 'verified';
  domain_label: string;
  summary: string;
  affected_stage: string;
  retryable: boolean;
  retry_after_s: number | null;
  evidence_signals: string[];
  next_steps: RunDiagnosisStep[];
  system_cannot_determine: string;
}

export interface ResearchEvidenceSummary {
  id: string;
  round: number;
  tool: string;
  stage: string;
  file: string;
  recorded_bytes: number | null;
  recorded_sha256: string;
  actual_sha256: string;
  verification_status: 'verified' | 'changed' | 'missing' | 'unverified_legacy' | 'restricted';
}

export interface IndependentNumericFieldCheck {
  target: string;
  sample_policy?: string;
  declared_n?: number | null;
  observed_n?: number | null;
  declared_value?: number | null;
  observed_value?: number | null;
  difference?: number | null;
  declared_unit?: string;
  observed_unit?: string;
  comparison_direction?: string;
  source_evidence_id?: string;
  source_locator?: string;
  status: 'consistent' | 'conflict' | 'insufficient' | string;
  status_label?: string;
  detail?: string;
}

export interface IndependentNumericComparison {
  direction?: string;
  left_label?: string;
  right_label?: string;
  left_value?: number | null;
  right_value?: number | null;
  difference?: number | null;
  unit?: string;
  status?: string;
  detail?: string;
}

export interface IndependentNumericCheck {
  schema_version?: string;
  overall_status: 'consistent' | 'conflict' | 'insufficient' | string;
  overall_label?: string;
  fields_checked?: number;
  fields_consistent?: number;
  fields_conflict?: number;
  fields_insufficient?: number;
  fields?: IndependentNumericFieldCheck[];
  comparisons?: IndependentNumericComparison[];
  limitations?: string[];
  scope_disclaimer?: string;
}

export interface ResearchFactDetail {
  fact_id: string;
  evidence_id?: string;
  locator?: string;
  summary?: string;
}

export interface ResearchGapItem {
  code?: string;
  check_index?: number;
  claim_id?: string;
  evidence_ids?: string[];
  fact_ids?: string[];
  detail?: string;
  actionable_hint?: string;
  reworkable?: boolean;
}

export interface ClauseVerifiedPart {
  dimension?: string;
  label: string;
  detail: string;
  evidence_ids?: string[];
  fact_ids?: string[];
  locators?: string[];
}

export interface ClauseMissingPart {
  dimension?: string;
  label: string;
  detail: string;
  required_material?: string;
  gap_code?: string;
}

export interface ResearchReviewCheckItem {
  index: number;
  item: string;
  statement?: string;
  limitation?: string;
  verdict: string;
  verdict_label: string;
  historical_verdict?: string;
  historical_verdict_label?: string;
  reaudit_status?: 'current_g4' | 'reaudited_changed' | 'reaudited_consistent' | 'legacy_unaudited' | string;
  reaudit_verdict?: string;
  reaudit_verdict_label?: string;
  reaudit_issues?: string[];
  verified_parts?: ClauseVerifiedPart[];
  missing_parts?: ClauseMissingPart[];
  model_verdict?: string;
  model_judgment?: string;
  model_stance?: string;
  rule_verdict?: string;
  evidence: string[];
  fact_ids?: string[];
  fact_details?: ResearchFactDetail[];
  model_fact_ids?: string[];
  model_evidence_ids?: string[];
  mapped_evidence_ids?: string[];
  evidence_binding_mode?: string;
  independent_numeric_check?: IndependentNumericCheck | null;
  locators?: string[];
  issues?: string[];
  gaps?: ResearchGapItem[];
  missing_dimensions?: string[];
}

export interface ResearchRemediationAction {
  action_id?: string;
  stage?: string;
  round?: number;
  gap_codes?: string[];
  action_type?: string;
  remediation_kind?: string;
  status?: string;
  before_evidence_ids?: string[];
  after_evidence_ids?: string[];
  added_evidence_ids?: string[];
  added_facts?: ResearchFactDetail[];
  relocated_facts?: ResearchFactDetail[];
  affected_checks?: number[];
  reused_workers?: string[];
  rerun_workers?: string[];
  failed_rework_workers?: string[];
  detail?: string;
}

export interface ResearcherTodoItem {
  code?: string;
  title?: string;
  detail?: string;
  required_material?: string;
}

export interface ResearchRemediationState {
  schema_version?: string;
  triggered?: boolean;
  extra_rounds_used?: number;
  max_extra_rounds?: number;
  actions?: ResearchRemediationAction[];
  before_after_reviews?: {
    round?: number;
    model_verdict?: string;
    rule_verdict?: string;
    effective_verdict?: string;
    gap_codes?: string[];
  }[];
  stop_reason?: string;
  researcher_todo?: ResearcherTodoItem[];
  reused_workers?: string[];
  rerun_workers?: string[];
}

export interface ResearchContextGuardEntry {
  phase?: string;
  context_limit?: number;
  estimated_tokens_before?: number;
  estimated_tokens_after?: number;
  max_tokens?: number;
  degraded?: boolean;
  degradation_steps?: string[];
}

export interface ResearchTaskPriorFailure {
  stage?: string;
  status?: string;
  reason?: string;
}

export interface ResearchRunSummary {
  kind: 'multi_role_research';
  project_id: string;
  conversation_id: string;
  assistant_message_id: string;
  run_id: string;
  title: string;
  created_at: number;
  source_replication_run_id: string;
  model: string;
  review_model: string;
  controlled_small_model: boolean;
  status: string;
  outcome: string;
  reason: string;
  error: string;
  phase: string;
  rounds_executed: number;
  max_rounds: number;
  calls: number;
  max_calls: number;
  elapsed_seconds: number;
  has_manifest: boolean;
  is_legacy_incomplete: boolean;
  incomplete?: boolean;
  task_completion?: {
    round?: number;
    incomplete?: boolean;
    done_tasks?: string[];
    failed_tasks?: string[];
    missing_or_blocked_tasks?: string[];
  } | null;
  folder: string;
  roles: string[];
  stages: { id?: string; agent?: string; model?: string; label?: string; round?: number; seconds?: number; status?: string }[];
  tasks: {
    round: number;
    task_id: string;
    name: string;
    depends_on: string[];
    status: string;
    seconds?: number;
    reason?: string;
    activity?: string;
    reworked?: boolean;
    rework_reason?: string;
    prior_failures?: ResearchTaskPriorFailure[];
  }[];
  http_concurrency: {
    total_recorded_calls?: number;
    http_overlap_detected?: boolean;
    max_concurrent_http?: number;
    max_overlap_ms?: number;
  };
  call_telemetry: {
    seq?: number;
    round?: number;
    phase?: string;
    role?: string;
    model?: string;
    attempt?: number;
    retries?: number;
    duration_s?: number;
    prompt_tokens?: number | null;
    completion_tokens?: number | null;
    finish_reason?: string;
    status?: string;
  }[];
  reviews: {
    round: number;
    verdict: string;
    verdict_label: string;
    model_verdict?: string;
    rule_verdict?: string;
    evidence: string[];
    gaps?: ResearchGapItem[];
    historical_reaudit?: {
      is_historical_replay?: boolean;
      changed_clause_count?: number;
      unaudited_clause_count?: number;
    };
    checks: ResearchReviewCheckItem[];
  }[];
  context_guard?: ResearchContextGuardEntry[];
  remediation?: ResearchRemediationState | null;
  gaps?: ResearchGapItem[];
  evidence: ResearchEvidenceSummary[];
  evidence_coverage: {
    registered_count: number;
    cited_count: number;
    registered_ids: string[];
    cited_ids: string[];
    uncited_ids: string[];
    repeated_single_citation: boolean;
    check_verdict_counts: Record<string, number>;
    warnings: string[];
  };
  diagnosis: RunDiagnosis;
}

export interface ResearchRunCompareSide {
  conversation_id: string;
  run_id: string;
  title: string;
  created_at: number;
  source_replication_run_id: string;
  model: string;
  controlled_small_model: boolean;
  roles: string[];
  rounds_executed: number;
  calls: number;
  status: string;
  outcome: string;
  review_verdict: string;
  review_verdict_label: string;
  evidence_registered: number;
  evidence_cited: number;
  evidence_cited_ids: string[];
  evidence_uncited_ids: string[];
  diagnosis_code: string;
  diagnosis_label: string;
  diagnosis_domain: string;
  elapsed_seconds: number;
  http_overlap_detected: boolean;
  max_concurrent_http: number;
  max_overlap_ms: number;
  is_legacy_incomplete: boolean;
}

export interface ResearchRunCompareResponse {
  kind: 'multi_role_research_comparison';
  project_id: string;
  same_source_replication: boolean;
  disclaimer: string;
  differences: string[];
  run_a: ResearchRunCompareSide;
  run_b: ResearchRunCompareSide;
}

export interface ResearchEvidenceDetail {
  project_id: string;
  conversation_id: string;
  run_id: string;
  source_replication_run_id: string;
  evidence_id: string;
  round: number;
  stage: string;
  tool: string;
  source_file: string;
  anchors: { pages: number[]; columns: string[] };
  input_summary: Record<string, string>;
  excerpt: string;
  verification_status: 'verified' | 'changed' | 'missing' | 'unverified_legacy' | 'restricted';
  verification_label: string;
  recorded_bytes: number | null;
  actual_bytes: number | null;
  recorded_sha256: string;
  actual_sha256: string;
  citing_checks: ResearchReviewCheckItem[];
  other_checks_count: number;
  evidence_gaps: string[];
  citation_text: string;
}

export interface ReplicationRunItem {
  id: string;
  project_id: string;
  conversation_id: string;
  assistant_message_id: string;
  source_run_id: string;
  method: string;
  effective_method: string;
  status: ReplicationVerdictStatus;
  offline_cache: boolean;
  paper_ref: string;
  paper_sha256: string;
  data_ref: string;
  data_sha256: string;
  folder: string;
  run_folder: string;
  legacy: boolean;
  audit_pack_available?: boolean;
  value_integrity_issues?: string[];
  target_gaps?: string[];
  diagnosis?: RunDiagnosis;
  record: ReplicationAuditRecord;
  created_at: number;
  updated_at: number;
}

export interface ReplicationCompareSummary {
  id: string;
  created_at: number;
  verdict_status: ReplicationVerdictStatus;
  verdict_label: string;
  effective_method: string;
  metric_description: string;
  paper_identifier: string;
  data_label: string;
  data_sha256: string;
  columns: string[];
  missing_policy?: string;
  missing_policy_label?: string;
  sensitivity_enabled?: boolean;
  target_value: string;
  target_numeric?: number | null;
  precision_digits?: number;
  unit: string;
  diff_unit?: string;
  used_rows: number;
  primary_value: number | null;
  check_value: number | null;
  delta_to_target?: number | null;
  value_integrity_issues?: string[];
  legacy?: boolean;
}

export interface ReplicationCompareResponse {
  project_id: string;
  baseline?: string;
  direction_label?: string;
  comparable: boolean;
  incomparable_reasons: string[];
  inconsistency_explanations?: { dimension: string; detail: string }[];
  metadata_gaps?: string[];
  identical_reproduction: boolean;
  target_same?: boolean;
  summary?: string;
  run_a: ReplicationCompareSummary;
  run_b: ReplicationCompareSummary;
  numeric_comparison: {
    unit?: string;
    diff_unit?: string;
    primary_diff: number;
    primary_relative_change?: number | null;
    check_diff: number;
    used_rows_diff: number;
    delta_to_target_a: number | null;
    delta_to_target_b: number | null;
    delta_to_target_diff?: number | null;
    component_diffs: { label: string; value_a: number; value_b: number; diff: number; unit?: string; diff_unit?: string }[];
    sensitivity_comparison: { n_a: number; n_b: number; value_a: number; value_b: number; diff: number; unit?: string; diff_unit?: string } | null;
  } | null;
}


// ---- Round 2 Track 2C: Project Literature Library & Page-Level Provenance ----

export interface LibraryPaper {
  id: string;
  title: string;
  authors?: string | string[];
  year?: number | string | null;
  journal?: string;
  venue?: string;
  doi?: string;
  citation_count?: number | null;
  cited_by_count?: number | null;
  abstract?: string;
  source_scope?: string;
  source?: string;
  local_pdf_path?: string;
  pdf_path?: string;
  has_pdf?: boolean;
  fulltext_status?: string;
  fulltext_pages?: number | null;
  page_count?: number;
  chunk_count?: number;
  screening_stage?: string;
  exclude_reason?: string;
  added_at?: string;
  updated_at?: string | number;
  [key: string]: unknown;
}

export interface LibraryStats {
  total: number;
  with_abstract: number;
  with_fulltext: number;
  chunk_count: number;
}

export interface LibraryListResponse {
  papers: LibraryPaper[];
  total?: number;
  stats?: LibraryStats;
}

export interface LibraryCollectResponse {
  ok: boolean;
  added: number;
  updated: number;
  pdfs_indexed: number;
  warnings?: string[];
  papers?: LibraryPaper[];
}

export interface LibraryUploadResponse {
  ok: boolean;
  paper?: LibraryPaper;
  error?: string;
}

export interface LibraryImportZoteroResponse {
  ok: boolean;
  zotero_reachable: boolean;
  imported?: number;
  error?: string;
}

export interface LibraryChunk {
  page_number: number;
  section?: string;
  source_scope?: string;
  text: string;
}

export interface LibraryChunksResponse {
  chunks: LibraryChunk[];
  page_number?: number;
  total?: number;
}

export interface LibraryQueryHit {
  paper_id: string;
  title: string;
  year?: number | string | null;
  doi?: string;
  page_number?: number;
  section?: string;
  quote: string;
  score?: number;
  rcs_summary?: string;
  rcs_score?: number;
  source_scope?: string;
}

export interface StructuredCitation {
  index: number;
  label: string;
  paper_id: string;
  title: string;
  year: number | null;
  doi?: string;
  page_number: number | null;
  exact_quote: string;
}

export type LibraryQueryCitation = StructuredCitation;

export interface LibraryQueryResponse {
  ok: boolean;
  mode: 'rcs' | 'bm25_only' | string;
  warning?: string;
  hits: LibraryQueryHit[];
  synthesis?: string;
  answer?: string;
  citations?: StructuredCitation[];
}

export interface LibraryMatrixCell {
  value: string;
  page_number?: number | null;
  exact_quote?: string;
  quote_verified?: boolean;
  match_score?: number;
  source_scope?: string;
}

export interface LibraryMatrixRow {
  paper_id: string;
  title: string;
  year?: number | string | null;
  doi?: string;
  fulltext_status?: string;
  cells: Record<string, LibraryMatrixCell>;
}

export interface LibraryMatrix {
  id: string;
  title: string;
  columns: string[];
  extraction_mode?: string;
  requires_model?: boolean;
  model_error?: string;
  rows: LibraryMatrixRow[];
  verification_summary?: {
    total?: number;
    verified?: number;
    abstract_only?: number;
    unverified?: number;
    [key: string]: unknown;
  };
}

export interface LibraryMatrixResponse {
  ok?: boolean;
  matrix: LibraryMatrix;
  requires_model?: boolean;
  model_error?: string;
}

export interface LibraryMatricesResponse {
  matrices: LibraryMatrix[];
}

// ---- Round 3 Track 3C: Research Gap Discovery, Precedent Check & Falsifiable Hypotheses ----

export interface HypothesisEvidenceAnchor {
  paper_id: string;
  title?: string;
  year?: number | string | null;
  doi?: string;
  page_number?: number | null;
  exact_quote?: string;
  quote_verified?: boolean;
  match_score?: number | null;
  source_scope?: string;
}

export interface PrecedentComparison {
  system_overlap?: string;
  method_overlap?: string;
  key_difference?: string;
}

export interface PrecedentItem {
  paper_id?: string | null;
  title: string;
  authors?: string | string[];
  year?: number | string | null;
  venue?: string;
  doi?: string;
  url?: string;
  source_origin: 'library' | 'external' | string;
  sources?: string[];
  overlap_score: number;
  matched_terms?: string[];
  abstract_snippet?: string;
  page_number?: number | null;
  exact_quote?: string;
  comparison?: PrecedentComparison | null;
}

export type NoveltyVerdict =
  | 'high_novelty'
  | 'partial_overlap'
  | 'likely_duplicate'
  | 'insufficient_evidence';

export interface PrecedentCheckResult {
  id?: string;
  ok?: boolean;
  project_id?: string;
  hypothesis_id?: string | null;
  idea_text: string;
  title?: string;
  novelty_verdict: NoveltyVerdict | string;
  verdict_label: string;
  confidence?: number | string | null;
  summary?: string | { text?: string; [key: string]: unknown };
  differentiation_advice?: string;
  decomposed_facets?: string[] | Record<string, unknown>;
  queries_used?: string[];
  queries?: string[];
  sources_checked?: string[];
  precedents: PrecedentItem[];
  mode?: string;
  local_only?: boolean;
  privacy_blocked?: boolean;
  warnings?: string[];
  errors?: string[] | Record<string, string>;
  created_at?: string | number;
}

export interface HypothesisFeasibility {
  synthesis_or_impl_difficulty?: string;
  required_characterization_or_data?: string[];
  compute_or_resource_cost?: string;
  key_failure_modes?: string[];
  mitigation_plan?: string;
}

export interface HypothesisFalsificationTest {
  latest_verdict?: EmpiricalEvidence['verdict'];
  evidence_records?: EmpiricalEvidence[];
  mvp_experiment?: string;
  control_groups?: string[];
  quantitative_metrics?: string[];
  falsification_threshold?: string;
  expected_timeline?: string;
}

export interface PairwiseDimensionNote {
  dimension?: string;
  label?: string;
  winner?: string;
  comment?: string;
  hypothesis_a?: string;
  hypothesis_b?: string;
  [key: string]: unknown;
}

export interface EmpiricalEvidence {
  kind: 'empirical_evidence';
  verdict: 'validated' | 'falsified' | 'inconclusive';
  summary: string;
  metrics: Record<string, unknown>;
  recorded_at: number;
}

export interface PairwiseReviewRecord {
  id?: string;
  match_id?: string;
  hypothesis_id?: string;
  mode?: 'multi_model_pairwise' | 'single_model_review' | 'requires_model' | string;
  review_mode?: 'multi_model_pairwise' | 'single_model_review' | 'requires_model' | string;
  opponent_id?: string;
  opponent_title?: string;
  hypothesis_a_id?: string;
  hypothesis_b_id?: string;
  winner_id?: string | null;
  loser_id?: string | null;
  outcome?: 'win' | 'loss' | 'tie' | 'critique' | string;
  reviewer_model?: string;
  reviewer_name?: string;
  reviewers?: string[];
  reviewer_models?: string[];
  rationale?: string;
  winner_reason?: string;
  criteria_breakdown?: Record<string, string> | PairwiseDimensionNote[];
  dimension_notes?: Record<string, string> | PairwiseDimensionNote[];
  dimensions?: Record<string, string> | PairwiseDimensionNote[];
  revision_suggestion?: string;
  revision_suggestions?: string[] | string | Record<string, string>;
  created_at?: string | number;
  [key: string]: unknown;
}

export interface PairwiseReviewerJudgment {
  profile_id?: string;
  reviewer_id?: string;
  reviewer_name?: string;
  reviewer_model?: string;
  model?: string;
  winner_id?: string | null;
  rationale?: string;
  criteria_breakdown?: Record<string, string> | PairwiseDimensionNote[];
  dimension_notes?: Record<string, string> | PairwiseDimensionNote[];
  dimensions?: Record<string, string> | PairwiseDimensionNote[];
  revision_suggestions?: string[] | string | Record<string, string>;
}

export interface PairwiseMatch {
  id?: string;
  match_id?: string;
  hypothesis_a_id: string;
  hypothesis_b_id: string;
  hypothesis_a_title?: string;
  hypothesis_b_title?: string;
  winner_id?: string | null;
  loser_id?: string | null;
  outcome?: 'win' | 'loss' | 'tie' | string;
  review_mode?: 'multi_model_pairwise' | 'single_model_review' | string;
  reviewer_models?: string[];
  reviewer_judgments?: PairwiseReviewerJudgment[];
  reviewer_ballots?: PairwiseReviewerJudgment[];
  rationale?: string;
  summary?: string;
  criteria_breakdown?: Record<string, string> | PairwiseDimensionNote[];
  dimension_notes?: Record<string, string> | PairwiseDimensionNote[];
  dimensions?: Record<string, string> | PairwiseDimensionNote[];
  revision_suggestions?: string[] | string | Record<string, string>;
  created_at?: string | number;
  [key: string]: unknown;
}

export interface ResearchGap {
  id?: string;
  title?: string;
  summary?: string;
  description?: string;
  evidence_anchors?: HypothesisEvidenceAnchor[];
  [key: string]: unknown;
}

export type HypothesisStatus =
  | 'draft'
  | 'verified'
  | 'selected'
  | 'rejected'
  | 'validated'
  | 'falsified'
  | 'inconclusive';

export interface ResearchHypothesis {
  id: string;
  project_id: string;
  title: string;
  gap_summary: string;
  hypothesis_statement: string;
  mechanism_rationale: string;
  evidence_anchors: HypothesisEvidenceAnchor[];
  novelty_verdict: NoveltyVerdict | string;
  precedent_check?: PrecedentCheckResult | null;
  feasibility: HypothesisFeasibility;
  falsification_test: HypothesisFalsificationTest;
  review_history?: (PairwiseReviewRecord | EmpiricalEvidence)[];
  pairwise_wins?: number;
  pairwise_losses?: number;
  status: HypothesisStatus;
  source_mode?: string;
  created_at?: string | number;
  updated_at?: string | number;
}

export interface LibraryHypothesesListResponse {
  hypotheses: ResearchHypothesis[];
  total: number;
}

export interface LibraryHypothesesGenerateResponse {
  ok: boolean;
  requires_model?: boolean;
  requires_library?: boolean;
  model_error?: string;
  warning?: string;
  gaps?: ResearchGap[];
  hypotheses?: ResearchHypothesis[];
}

export interface LibraryHypothesisPatchResponse {
  ok: boolean;
  hypothesis: ResearchHypothesis;
}

export interface LibraryHypothesisDeleteResponse {
  ok?: boolean;
  deleted: boolean;
  hypothesis_id: string;
}

export interface LibraryPrecedentCheckResponse {
  ok: boolean;
  check: PrecedentCheckResult;
  hypothesis?: ResearchHypothesis | null;
}

export interface LibraryPrecedentChecksListResponse {
  checks: PrecedentCheckResult[];
  total: number;
}

export interface LibraryPairwiseReviewResponse {
  ok: boolean;
  review_mode: 'multi_model_pairwise' | 'single_model_review' | 'requires_model';
  requires_model?: boolean;
  model_error?: string;
  warning?: string;
  reviewers?: Array<{ id: string; name: string; model: string }>;
  matches?: PairwiseMatch[];
  critiques?: PairwiseReviewRecord[];
  hypotheses?: ResearchHypothesis[];
}

export interface LibraryHypothesisHandoffResponse {
  ok: boolean;
  hypothesis_id: string;
  prompt: string;
  workflow_mode?: string;
}
