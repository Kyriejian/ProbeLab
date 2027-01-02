export type MatchMode = 'exact' | 'normalized' | 'token_approx' | 'page_only';

export type ScreeningStage =
  | 'identification'
  | 'screening'
  | 'eligibility'
  | 'identified'
  | 'screened'
  | 'included'
  | 'excluded'
  | 'awaiting';

export type JobStatus =
  | 'queued'
  | 'running'
  | 'interrupted'
  | 'cancelling'
  | 'cancelled'
  | 'completed'
  | 'failed';

export type UsageMeasurementKind = 'provider_reported' | 'estimated' | 'mixed' | 'unknown';

export interface R8Capabilities {
  pdfLayout: boolean;
  pdfSafe: boolean;
  citationsIo: boolean;
  prisma: boolean;
  jobs: boolean;
  usageLedger: boolean;
}

export interface PdfLayoutBlock {
  block_id: string;
  page_number: number;
  column?: number;
  order?: number;
  section?: string;
  kind?: 'heading' | 'paragraph' | 'table' | 'figure_caption' | 'equation' | 'reference' | string;
  text: string;
  bbox?: [number, number, number, number] | null;
  source_scope?: string;
}

export interface PdfPageLayoutResponse {
  available: boolean;
  paper_id: string;
  page_number: number;
  total_pages?: number;
  width?: number;
  height?: number;
  blocks: PdfLayoutBlock[];
  source?: 'layout_engine' | 'chunks_fallback' | 'unavailable';
  notice?: string;
}

export interface CitationImportRequest {
  format: 'auto' | 'bibtex' | 'ris' | 'doi_list';
  content: string;
  filename?: string;
  deduplicate?: boolean;
}

export interface CitationImportDegradation {
  entry?: string;
  field?: string;
  reason: string;
}

export interface CitationImportResponse {
  ok: boolean;
  available?: boolean;
  format?: string;
  imported: number;
  duplicates: number;
  failed: number;
  degraded_fields: CitationImportDegradation[];
  errors: string[];
  message?: string;
}

export interface ScreeningUpdateResponse {
  ok: boolean;
  available?: boolean;
  paper_id: string;
  stage: ScreeningStage;
  reason?: string;
  updated_at?: string;
  message?: string;
}

export interface PrismaSummaryResponse {
  available: boolean;
  project_id: string;
  identified: number;
  duplicates_removed: number;
  screened: number;
  included: number;
  excluded: number;
  awaiting: number;
  exclusion_reasons: Array<{ reason: string; count: number }>;
  updated_at?: string;
  message?: string;
}

export interface BackgroundJobItem {
  job_id: string;
  kind: string;
  title: string;
  status: JobStatus;
  project_id?: string | null;
  conversation_id?: string | null;
  progress?: number | null;
  message?: string | null;
  cancellable?: boolean;
  created_at?: string | number;
  started_at?: string | number | null;
  updated_at?: string | number | null;
}

export interface BackgroundJobsResponse {
  available: boolean;
  jobs: BackgroundJobItem[];
  active_count: number;
  message?: string;
}

export interface CancelJobResponse {
  ok: boolean;
  available?: boolean;
  job_id: string;
  status?: JobStatus;
  message?: string;
}

export interface KillAllActivityResponse {
  ok: boolean;
  available?: boolean;
  cancelled_jobs: number;
  stopped_conversations: number;
  message?: string;
}

export interface TokenCostBucket {
  provider_tokens: number;
  estimated_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number | null;
  unknown_price_calls: number;
  calls: number;
  measurement: UsageMeasurementKind;
}

export interface ConversationUsageSummary {
  available: boolean;
  conversation_id: string;
  session: TokenCostBucket;
  today: TokenCostBucket;
  today_scope?: 'global' | 'session';
  currency?: string;
  pricing_note?: string;
  budget_warning?: string | null;
  message?: string;
}

export interface ProjectBudget {
  available: boolean;
  project_id: string;
  daily_limit_usd: number | null;
  monthly_limit_usd: number | null;
  warn_ratio: number;
  spent_today_usd: number | null;
  spent_month_usd: number | null;
  hard_stop: boolean;
  period?: string;
  configured?: boolean;
  soft_usd?: number;
  hard_usd?: number;
  spent_usd?: number | null;
  soft_exceeded?: boolean;
  hard_exceeded?: boolean;
  allowed?: boolean;
  status?: string;
  warning?: string;
  message?: string;
}

export interface UpdateProjectBudgetRequest {
  daily_limit_usd?: number | null;
  monthly_limit_usd?: number | null;
  warn_ratio?: number;
  hard_stop?: boolean;
  period?: 'daily' | 'weekly' | 'monthly' | 'total';
  soft_usd?: number | null;
  hard_usd?: number | null;
}

export interface EvidencePeekTarget {
  paperId?: string;
  title: string;
  year?: number | string | null;
  doi?: string;
  pageNumber?: number | null;
  exactQuote?: string;
  sourceScope?: string;
  blockId?: string | null;
  matchMode?: MatchMode;
  matchReason?: string;
  status?: 'fulltext' | 'abstract' | 'unverified';
  humanVerified?: boolean;
  hasLocalPdf?: boolean;
  abstract?: string;
  url?: string;
  authors?: string[];
  venue?: string;
}
