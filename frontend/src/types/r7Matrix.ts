import type { LibraryMatrix, LibraryMatrixCell, LibraryMatrixRow } from '../types';

export interface MatrixPreset {
  id: string;
  label: string;
  discipline: string;
  description: string;
  columns: string[];
}

export interface AuditableMatrixCell extends LibraryMatrixCell {
  original_value?: string;
  verified?: boolean;
  manual_verified?: boolean;
  edited_at?: string;
  note?: string;
  source_quote?: string;
}

export interface AuditableMatrixRow extends Omit<LibraryMatrixRow, 'cells'> {
  cells: Record<string, AuditableMatrixCell>;
}

export interface AuditableLibraryMatrix extends Omit<LibraryMatrix, 'rows'> {
  preset_id?: string;
  rows: AuditableMatrixRow[];
}

export type CrystalOriginType = 'internal' | 'literature';

export interface CrystalItem {
  id: string;
  project_id: string;
  title: string;
  content: string;
  summary?: string;
  origin_type: CrystalOriginType;
  source_kind?: string;
  source_quote?: string;
  page_number?: number | null;
  paper_id?: string;
  doi?: string;
  citation_key?: string;
  status: string;
  pinned?: boolean;
  tags?: string[];
  created_at?: string | number;
  updated_at?: string | number;
}

export type BooktabsAlign = 'l' | 'c' | 'r';

export interface BooktabsTableSpec {
  caption: string;
  label: string;
  headers: string[];
  rows: string[][];
  alignments?: BooktabsAlign[];
  note?: string;
  source_label?: string;
  sub_tables?: Array<{
    caption: string;
    label: string;
    headers: string[];
    rows: string[][];
    alignments?: BooktabsAlign[];
  }>;
}

export interface BooktabsExportResult {
  latex: string;
  markdown: string;
  csv: string;
  mode: 'server' | 'local';
  warning?: string;
}

export interface ScientificUnitChip {
  label: string;
  value: string;
  hint: string;
}

export interface CrystalOpenDetail {
  title: string;
  content: string;
  origin_type: CrystalOriginType;
  source_kind?: string;
  source_quote?: string;
  page_number?: number | null;
  paper_id?: string;
  doi?: string;
  citation_key?: string;
  project_id?: string;
  status?: 'candidate' | 'verified' | 'superseded' | string;
}

export interface R7Capabilities {
  matrixPresets: boolean;
  crystals: boolean;
  booktabs: boolean;
}
