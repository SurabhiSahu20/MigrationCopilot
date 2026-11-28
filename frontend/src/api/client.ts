import {
  RoleType,
  User,
  UploadResponse,
  MigrationStatus,
  ProfileResponse,
  MappingResponse,
  ValidationResponse,
  DedupResponse,
  ReviewQueueResponse
} from './types';

const BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

export async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${BASE_URL}${endpoint}`;
  const headers = new Headers(options.headers || {});
  
  if (!(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(url, {
    ...options,
    headers,
    credentials: 'include', // Includes HttpOnly signed session cookies
  });

  if (!res.ok) {
    let errorDetail = 'Request failed';
    try {
      const errJson = await res.json();
      errorDetail = errJson.detail || JSON.stringify(errJson);
    } catch {
      errorDetail = await res.text() || res.statusText;
    }
    const error = new Error(errorDetail);
    (error as any).status = res.status;
    throw error;
  }

  return res.json();
}

export const authApi = {
  login: (role: RoleType, password: string) =>
    apiRequest<{ user_id: string; display_name: string; role: RoleType; token: string }>(
      '/api/auth/login',
      {
        method: 'POST',
        body: JSON.stringify({ role, password }),
      }
    ),
  logout: () => apiRequest<{ status: string }>('/api/auth/logout', { method: 'POST' }),
  me: () => apiRequest<User>('/api/auth/me'),
};

export const uploadApi = {
  loadSynthetic: () =>
    apiRequest<UploadResponse>('/api/upload/synthetic', { method: 'POST' }),
  uploadFiles: (files: FormData, migrationId?: string) => {
    if (migrationId) files.append('migration_id', migrationId);
    return apiRequest<UploadResponse>('/api/upload/files', {
      method: 'POST',
      body: files,
    });
  },
};

export const profileApi = {
  getProfile: (migrationId: string) =>
    apiRequest<ProfileResponse>(`/api/profile/${migrationId}`),
};

export const mappingApi = {
  runMapping: (migrationId: string) =>
    apiRequest<MappingResponse>(`/api/mapping/${migrationId}/run`, { method: 'POST' }),
  getMappings: (migrationId: string, table?: string) => {
    const url = table ? `/api/mapping/${migrationId}?table=${table}` : `/api/mapping/${migrationId}`;
    return apiRequest<MappingResponse>(url);
  },
  confirmProposal: (migrationId: string, proposalId: string) =>
    apiRequest<{ status: string }>(`/api/mapping/${migrationId}/proposal/${proposalId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: 'confirmed' }),
    }),
  confirmAllHighConfidence: (migrationId: string) =>
    apiRequest<{ status: string }>(`/api/mapping/${migrationId}/confirm-all`, { method: 'POST' }),
  resolveQuarantine: (
    migrationId: string,
    quarantineId: string,
    action: string,
    targetTable?: string,
    targetColumn?: string
  ) =>
    apiRequest<{ status: string }>(`/api/mapping/${migrationId}/quarantine/${quarantineId}`, {
      method: 'PATCH',
      body: JSON.stringify({ action, target_table: targetTable, target_column: targetColumn }),
    }),
};

export const validationApi = {
  runValidation: (migrationId: string) =>
    apiRequest<ValidationResponse>(`/api/validation/${migrationId}/run`, { method: 'POST' }),
  getFindings: (migrationId: string, tier?: number, ruleId?: string) => {
    let url = `/api/validation/${migrationId}/findings?`;
    if (tier !== undefined) url += `tier=${tier}&`;
    if (ruleId) url += `rule_id=${ruleId}&`;
    return apiRequest<{ migration_id: string; count: number; findings: any[] }>(url);
  },
};

export const dedupApi = {
  runDedup: (migrationId: string) =>
    apiRequest<DedupResponse>(`/api/dedup/${migrationId}/run`, { method: 'POST' }),
  getClusters: (migrationId: string, tier?: number) => {
    const url = tier !== undefined ? `/api/dedup/${migrationId}/clusters?tier=${tier}` : `/api/dedup/${migrationId}/clusters`;
    return apiRequest<{ migration_id: string; cluster_count: number; clusters: any[] }>(url);
  },
  getLineage: (migrationId: string) =>
    apiRequest<{ migration_id: string; count: number; lineage: any[] }>(`/api/dedup/${migrationId}/lineage`),
};

export const reviewApi = {
  runRouting: (migrationId: string) =>
    apiRequest<{ migration_id: string; tier1_auto_applied_count: number; tier2_queue_count: number; tier3_queue_count: number; unexplained_dollars: number }>(
      `/api/routing/${migrationId}/run`,
      { method: 'POST' }
    ),
  getQueue: (migrationId: string, tier?: number, status?: string) => {
    let url = `/api/review/${migrationId}/queue?`;
    if (tier !== undefined) url += `tier=${tier}&`;
    if (status) url += `status=${status}&`;
    return apiRequest<ReviewQueueResponse>(url);
  },
  decide: (
    migrationId: string,
    reviewId: string,
    decision: string,
    decisionNote: string,
    resolvedAmount?: number,
    actionType?: string
  ) =>
    apiRequest<{ status: string; review_id: string; decision: string; reviewer: string; unexplained_dollars: number }>(
      `/api/review/${migrationId}/decide`,
      {
        method: 'POST',
        body: JSON.stringify({
          review_id: reviewId,
          decision,
          decision_note: decisionNote,
          resolved_amount: resolvedAmount,
          action_type: actionType,
        }),
      }
    ),
};

export const migrationApi = {
  getStatus: (migrationId: string) =>
    apiRequest<MigrationStatus>(`/api/migrations/${migrationId}/status`),
};
