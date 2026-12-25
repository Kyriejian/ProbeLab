export type AppView =
  | 'auto_discovery'
  | 'projects'
  | 'boards'
  | 'missions'
  | 'plans'
  | 'brainstorm'
  | 'focused'
  | 'paper'
  | 'images'
  | 'skills';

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
  phase: 'propose' | 'critique' | 'synthesize' | 'done';
  enable_critique: boolean;
  entries: CouncilEntry[];
  synthesis: string;
  synthesizer_name: string;
  live_count: number;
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
  stat_sanity_issues: { severity: string; code: string; line: number; value: string; excerpt: string; message: string }[];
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
  stage: 'diverge' | 'critique' | 'evolve' | 'commit';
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

export type KnowledgeCardStatus = 'active' | 'superseded' | 'deprecated';

export type PipelineStageStatus = 'not_started' | 'in_progress' | 'completed' | 'blocked';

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
  context: string;
}

export interface ProjectKnowledgeSummary {
  active_total: number;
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
  distilled_mode?: 'llm_hybrid' | 'deterministic_only' | 'deterministic_fallback';
  model?: string;
  new_syntheses?: number;
  superseded_ids?: string[];
  note?: string;
}

// ---- Round 5A: Alma-Inspired Scientific Harness Primitives ----

export type ReferenceKind =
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
  created_at: number;
  updated_at: number;
  cards: BoardCardItem[];
  counts: Record<BoardColumnStatus, number>;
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
  criteria: SprintCriterion[];
  negotiation_log: { ts: number; actor: string; note: string }[];
  status: 'draft' | 'agreed' | 'revised';
  created_at: number;
  updated_at: number;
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
  generator_conversation_id: string;
  evaluator_conversation_id: string;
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
  contracts: SprintContract[];
  active_contract: SprintContract | null;
  evaluations: SprintEvaluation[];
  latest_evaluation: SprintEvaluation | null;
  generator_running?: boolean;
  generator_elapsed_s?: number;
  generator_preview?: string;
  workspace_files?: string[];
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
