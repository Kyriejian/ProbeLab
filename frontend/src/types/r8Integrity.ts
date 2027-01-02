export type AnalysisRunKind = 'stats_test' | 'curve_fit' | 'repro_run' | string;

export interface AnalysisRunRecord {
  id: string;
  project_id: string;
  kind: AnalysisRunKind;
  test_type?: string;
  model_type?: string;
  method?: string;
  dataset_label?: string;
  dataset_sha256?: string;
  title?: string;
  summary?: string;
  inputs?: Record<string, unknown>;
  data?: Record<string, unknown>;
  options?: Record<string, unknown>;
  result?: Record<string, unknown>;
  reproduce_python?: string;
  warnings?: string[];
  created_at?: number;
  updated_at?: number;
}

export interface StaleLineageEdge {
  id: string;
  project_id: string;
  source_kind: string;
  source_id: string;
  source_label?: string;
  target_kind: string;
  target_id: string;
  target_label?: string;
  reason?: string;
  status?: 'stale' | 'acked' | 'fresh' | string;
  detected_at?: number;
  updated_at?: number;
  acked_at?: number | null;
}

export type QualityGateStatus = 'pass' | 'warn' | 'block' | 'info';

export interface QualityGateIssueItem {
  bib_key?: string;
  ref?: string;
  crystal_id?: string;
  title?: string;
  status?: string;
  reason?: string;
  field?: string;
  leak_type?: string;
  preview?: string;
  missing_fields?: string[];
  completeness?: string;
  source_label?: string;
  target_label?: string;
  edge_id?: string;
  line_no?: number;
  lines?: number[];
  verification_invalidated?: boolean;
  verification_invalidated_reason?: string;
}

export interface QualityGateCheckItem {
  id: string;
  category?: string;
  label: string;
  status: QualityGateStatus | string;
  detail?: string;
  suggestion?: string;
  count?: number;
  line_numbers?: number[];
  items?: QualityGateIssueItem[];
  blocking?: boolean;
}

export interface PaperQualityGateSummary {
  total: number;
  pass: number;
  warn: number;
  block: number;
}

export interface PaperQualityGateReport {
  paper_id: string;
  project_id?: string;
  overall_status: QualityGateStatus | string;
  passed: boolean;
  score?: number | null;
  summary: PaperQualityGateSummary;
  checks: QualityGateCheckItem[];
  checked_at?: number;
  mode?: string;
  export_allowed?: boolean;
}

export interface EvidencePeekTarget {
  paperId: string;
  pageNumber?: number | null;
  quote?: string;
  chunkId?: string;
}

export interface R8Capabilities {
  analysisRuns: boolean;
  lineage: boolean;
  qualityGate: boolean;
}
