import { ApiError } from './api';

/**
 * Relative API base aligned with `src/api.ts` (Vite dev proxy / same-origin backend).
 */
export const COMMERCIAL_API_BASE = '';

export interface OnboardingStatus {
  is_empty_workspace: boolean;
  has_configured_model: boolean;
  has_demo_project: boolean;
  demo_project_id: string | null;
  demo_key: string;
  offline_ready_features: string[];
}

export interface DemoProjectCounts {
  papers: number;
  chunks: number;
  hypotheses: number;
  cards: number;
  papers_draft: number;
  data_files: number;
}

export interface SeedDemoResponse {
  ok: boolean;
  created: boolean;
  demo_key: string;
  project_id: string;
  project_name: string;
  counts: DemoProjectCounts;
}

export interface ExportArchiveResult {
  ok: true;
  filename: string;
  sizeBytes: number;
}

export interface ImportArchiveResponse {
  ok: boolean;
  project_id: string;
  project_name: string;
  imported_counts: Record<string, number>;
  verified_files: number;
}

export interface DownloadDiagnosticsResult {
  ok: true;
  filename: string;
  sizeBytes: number;
}

export type VersionCheckStatus = 'offline_skipped' | 'up_to_date' | 'update_available';

export interface VersionCheckResponse {
  status: VersionCheckStatus;
  current_version: string;
  latest_version: string;
  update_available: boolean;
  network_used: boolean;
  reason?: string;
  release_notes?: string;
  download_url?: string;
  sha256?: string;
}

export type LicenseEdition = 'community' | 'pro' | 'lab';

export type LicenseStatusCode =
  | 'community_default'
  | 'active'
  | 'expired'
  | 'invalid_format'
  | 'invalid_signature';

export interface LicenseEntitlements {
  can_read_local_data: boolean;
  can_export_archive: boolean;
  can_export_paper: boolean;
  can_run_offline_stats: boolean;
  max_parallel_agents: number;
  multi_model_council: boolean;
  batch_literature_matrix: boolean;
  team_seat_management: boolean;
  priority_support: boolean;
}

export interface LicenseStatusResponse {
  status: LicenseStatusCode;
  valid: boolean;
  edition: LicenseEdition;
  licensed_edition: LicenseEdition | null;
  licensee: string;
  seats: number;
  issued_at: string | null;
  expires_at: string | null;
  alg: string | null;
  key_id: string | null;
  offline_verified: boolean;
  entitlements: LicenseEntitlements;
  message: string;
}

export interface ActivateLicenseResponse extends LicenseStatusResponse {
  ok: boolean;
}

export interface RemoveLicenseResponse extends LicenseStatusResponse {
  ok: boolean;
  removed: boolean;
}

export interface ProbelabRuntimeInfo {
  platform: string;
  arch: string;
  appVersion: string;
  isPackaged: boolean;
  dataDir: string;
  logFile: string;
  backendUrl: string | null;
  nativeSplashShown: boolean;
}

export interface ProbelabDesktopBridge {
  pickDirectory?: () => Promise<string | null>;
  revealPath?: (targetPath: string) => void;
  getRuntimeInfo?: () => Promise<ProbelabRuntimeInfo>;
  getSplashState?: () => Promise<{ nativeSplashShown: boolean }>;
  retryBackend?: () => Promise<void>;
  openLogDir?: () => void;
  onBackendCrashed?: (callback: (payload: unknown) => void) => () => void;
  onRendererGone?: (callback: (payload: unknown) => void) => () => void;
}

declare global {
  interface Window {
    probelabDesktop?: Partial<ProbelabDesktopBridge>;
  }
}

/**
 * Safely retrieve the native Electron preload bridge (`probelabDesktop` with legacy fallback).
 * Uses a local cast for the legacy alias to avoid duplicate global Window interface declarations.
 */
export function getDesktopBridge(): ProbelabDesktopBridge | null {
  if (typeof window === 'undefined') return null;
  const w = window as Window & { deeplabDesktop?: Partial<ProbelabDesktopBridge> };
  const bridge = w.probelabDesktop || w.deeplabDesktop;
  return bridge && typeof bridge === 'object' ? bridge : null;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

async function readErrorMessage(resp: Response): Promise<string> {
  let msg = `HTTP ${resp.status}`;
  const txt = await resp.text();
  try {
    const data = JSON.parse(txt) as { detail?: string; message?: string };
    msg = data.detail || data.message || msg;
  } catch {
    if (txt) msg = txt.slice(0, 300);
  }
  return msg;
}

async function reqJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${COMMERCIAL_API_BASE}${path}`, init);
  if (!resp.ok) {
    throw new ApiError(resp.status, await readErrorMessage(resp));
  }
  return resp.json() as Promise<T>;
}

function parseContentDispositionFilename(headerValue: string | null, fallback: string): string {
  if (!headerValue) return fallback;
  const utf8Match = headerValue.match(/filename\*\s*=\s*UTF-8''([^;\r\n]+)/i);
  if (utf8Match?.[1]) {
    try {
      const decoded = decodeURIComponent(utf8Match[1].trim().replace(/^"|"$/g, ''));
      if (decoded) return decoded;
    } catch {
      // fall through to plain filename match
    }
  }
  const plainMatch = headerValue.match(/filename\s*=\s*(?:"([^";\r\n]+)"|([^;\r\n]+))/i);
  const raw = (plainMatch?.[1] || plainMatch?.[2] || '').trim();
  if (!raw) return fallback;
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

async function downloadBinaryBlob(
  path: string,
  fallbackFilename: string,
): Promise<{ filename: string; sizeBytes: number }> {
  const resp = await fetch(`${COMMERCIAL_API_BASE}${path}`, { method: 'GET' });
  if (!resp.ok) {
    throw new ApiError(resp.status, await readErrorMessage(resp));
  }
  const blob = await resp.blob();
  const filename = parseContentDispositionFilename(
    resp.headers.get('content-disposition'),
    fallbackFilename,
  );
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return { filename, sizeBytes: blob.size };
}

// ---- Onboarding & Demo Seeding ----

export function getOnboardingStatus(): Promise<OnboardingStatus> {
  return reqJson<OnboardingStatus>('/api/onboarding/status');
}

export function seedDemoProject(): Promise<SeedDemoResponse> {
  return reqJson<SeedDemoResponse>('/api/onboarding/seed-demo', {
    method: 'POST',
  });
}

// ---- Portable `.probelab.zip` Project Archive ----

export async function exportProjectArchive(
  projectId: string,
  fallbackName?: string,
): Promise<ExportArchiveResult> {
  const safeSlug = (fallbackName || projectId || 'project')
    .trim()
    .replace(/[^A-Za-z0-9\-_]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .toLowerCase() || 'project';
  const result = await downloadBinaryBlob(
    `/api/projects/${encodeURIComponent(projectId)}/archive/export`,
    `${safeSlug}.probelab.zip`,
  );
  return { ok: true, ...result };
}

export function importProjectArchive(file: File): Promise<ImportArchiveResponse> {
  const formData = new FormData();
  formData.append('file', file);
  return reqJson<ImportArchiveResponse>('/api/projects/archive/import', {
    method: 'POST',
    body: formData,
  });
}

// ---- Diagnostics Bundle & Offline-First Version Check ----

export async function downloadDiagnosticsBundle(): Promise<DownloadDiagnosticsResult> {
  const result = await downloadBinaryBlob(
    '/api/diagnostics/bundle',
    'probelab-diagnostics.zip',
  );
  return { ok: true, ...result };
}

export function checkSystemVersion(allowNetwork = false): Promise<VersionCheckResponse> {
  const flag = allowNetwork ? 'true' : 'false';
  return reqJson<VersionCheckResponse>(`/api/system/version-check?allow_network=${flag}`);
}

// ---- Offline Commercial Licensing & Entitlements ----

export function getLicenseStatus(): Promise<LicenseStatusResponse> {
  return reqJson<LicenseStatusResponse>('/api/license/status');
}

export function activateLicense(licenseKey: string): Promise<ActivateLicenseResponse> {
  return reqJson<ActivateLicenseResponse>('/api/license/activate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ license_key: licenseKey.trim() }),
  });
}

export function removeLicense(): Promise<RemoveLicenseResponse> {
  return reqJson<RemoveLicenseResponse>('/api/license', {
    method: 'DELETE',
  });
}
