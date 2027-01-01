export type CrystalScope = 'project' | 'global';

export type CrystalType =
  | 'insight'
  | 'formula'
  | 'protocol'
  | 'dataset_fact'
  | 'pitfall'
  | 'literature_note';

export type CrystalStatus = 'candidate' | 'verified' | 'superseded';

export type CrystalSourceKind =
  | 'literature_quote'
  | 'statistical_result'
  | 'repro_verification'
  | 'figure_artifact'
  | 'research_note';

export interface ResearchCrystal {
  id: string;
  project_id: string;
  scope: CrystalScope;
  crystal_type: CrystalType;
  status: CrystalStatus;
  source_kind: CrystalSourceKind;
  source_origin_label?: string;
  title: string;
  content: string;
  evidence_quote: string;
  source_uri: string;
  source_label: string;
  citation_key: string;
  supersedes_id: string;
  tags: string[];
  pinned: boolean;
  auto_recall: boolean;
  usage_count: number;
  created_at: number;
  updated_at: number;
  relevance_score?: number;
}

export interface CrystalCounts {
  total: number;
  verified: number;
  candidate: number;
  superseded: number;
  pinned: number;
  auto_recall_active: number;
}

export interface CrystalCreateInput {
  project_id?: string;
  scope?: CrystalScope;
  crystal_type?: CrystalType;
  status?: CrystalStatus;
  source_kind?: CrystalSourceKind;
  title: string;
  content?: string;
  evidence_quote?: string;
  source_uri?: string;
  source_label?: string;
  citation_key?: string;
  supersedes_id?: string;
  tags?: string[];
  pinned?: boolean;
  auto_recall?: boolean;
}

export interface CrystalUpdateInput {
  scope?: CrystalScope;
  crystal_type?: CrystalType;
  status?: CrystalStatus;
  source_kind?: CrystalSourceKind;
  title?: string;
  content?: string;
  evidence_quote?: string;
  source_uri?: string;
  source_label?: string;
  citation_key?: string;
  supersedes_id?: string;
  tags?: string[];
  pinned?: boolean;
  auto_recall?: boolean;
}

export interface CrystalBridgeKnowledgeInput {
  scope?: CrystalScope;
  pinned?: boolean | null;
  auto_recall?: boolean;
  crystal_type?: CrystalType | null;
}

export interface CrystalListParams {
  project_id?: string;
  scope?: CrystalScope | 'all';
  crystal_type?: CrystalType | 'all';
  status?: CrystalStatus | 'all';
  q?: string;
  pinned_only?: boolean;
  include_global?: boolean;
  limit?: number;
}

export interface CrystalListResponse {
  crystals: ResearchCrystal[];
  counts?: CrystalCounts;
}

export interface CrystalRecallParams {
  project_id?: string;
  q?: string;
  limit?: number;
  crystal_type?: CrystalType | 'all';
}

export interface CrystalRecallResponse {
  crystals: ResearchCrystal[];
  count: number;
  project_id: string;
  query: string;
}

export interface CrystalMutationResponse {
  ok: boolean;
  crystal: ResearchCrystal;
  source_card_id?: string;
}

export interface CrystalDeleteResponse {
  ok: boolean;
  deleted: boolean;
  id: string;
}
