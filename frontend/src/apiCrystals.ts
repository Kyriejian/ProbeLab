import type {
  CrystalBridgeKnowledgeInput,
  CrystalCreateInput,
  CrystalDeleteResponse,
  CrystalListParams,
  CrystalListResponse,
  CrystalMutationResponse,
  CrystalRecallParams,
  CrystalRecallResponse,
  CrystalUpdateInput,
} from './types/r7Crystals';

export class CrystalApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'CrystalApiError';
    this.status = status;
  }
}

export function isCrystalRouteUnavailable(err: unknown): boolean {
  if (err instanceof CrystalApiError) {
    return err.status === 404 || err.status === 405 || err.status === 501 || err.status === 502 || err.status === 503;
  }
  return err instanceof TypeError;
}

async function crystalRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const contentType = response.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        const body = (await response.json()) as { detail?: string; error?: string };
        message = body.detail || body.error || message;
      } else {
        const text = await response.text();
        if (text.trim()) message = text.trim();
      }
    } catch {
      // Keep generic HTTP error message.
    }
    throw new CrystalApiError(response.status, message);
  }
  return response.json() as Promise<T>;
}

const jsonInit = (method: 'POST' | 'PATCH' | 'DELETE', body?: unknown): RequestInit => ({
  method,
  headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const apiCrystals = {
  list(params: CrystalListParams = {}, signal?: AbortSignal) {
    const qs = new URLSearchParams();
    if (params.project_id) qs.set('project_id', params.project_id);
    if (params.scope && params.scope !== 'all') qs.set('scope', params.scope);
    if (params.crystal_type && params.crystal_type !== 'all') qs.set('crystal_type', params.crystal_type);
    if (params.status && params.status !== 'all') qs.set('status', params.status);
    if (params.q && params.q.trim()) qs.set('q', params.q.trim());
    if (params.pinned_only) qs.set('pinned_only', 'true');
    if (params.include_global === false) qs.set('include_global', 'false');
    if (typeof params.limit === 'number') qs.set('limit', String(params.limit));
    const suffix = qs.toString();
    return crystalRequest<CrystalListResponse>(`/api/crystals${suffix ? `?${suffix}` : ''}`, { signal });
  },

  recall(params: CrystalRecallParams = {}, signal?: AbortSignal) {
    const qs = new URLSearchParams();
    qs.set('project_id', params.project_id || 'default');
    if (params.q && params.q.trim()) qs.set('q', params.q.trim());
    if (typeof params.limit === 'number') qs.set('limit', String(params.limit));
    if (params.crystal_type && params.crystal_type !== 'all') qs.set('crystal_type', params.crystal_type);
    return crystalRequest<CrystalRecallResponse>(`/api/crystals/recall?${qs.toString()}`, { signal });
  },

  create(input: CrystalCreateInput) {
    return crystalRequest<CrystalMutationResponse>('/api/crystals', jsonInit('POST', input));
  },

  update(crystalId: string, patch: CrystalUpdateInput) {
    return crystalRequest<CrystalMutationResponse>(
      `/api/crystals/${encodeURIComponent(crystalId)}`,
      jsonInit('PATCH', patch),
    );
  },

  remove(crystalId: string) {
    return crystalRequest<CrystalDeleteResponse>(
      `/api/crystals/${encodeURIComponent(crystalId)}`,
      jsonInit('DELETE'),
    );
  },

  fromKnowledge(cardId: string, body: CrystalBridgeKnowledgeInput = {}) {
    return crystalRequest<CrystalMutationResponse>(
      `/api/crystals/from-knowledge/${encodeURIComponent(cardId)}`,
      jsonInit('POST', body),
    );
  },
};
