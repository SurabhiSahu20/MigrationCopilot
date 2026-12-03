import {
  RoleType,
  User,
  UploadResponse,
  MigrationStatus,
  ProfileResponse,
  MappingResponse,
  ValidationFinding,
  ValidationSummary,
  ValidationResponse,
  DedupResponse,
  EvaluationResult,
  ReportPreview,
  ReportSignoff,
  ReviewDecision,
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
      errorDetail = Array.isArray(errJson.detail)
        ? errJson.detail.map((issue: { msg: string }) => issue.msg).join(' ')
        : errJson.detail || JSON.stringify(errJson);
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
    return apiRequest<{ migration_id: string; count: number; findings: ValidationFinding[]; summary: ValidationSummary }>(url);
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
    apiRequest<{ migration_id: string; tier1_auto_applied_count: number; tier2_queue_count: number; tier3_queue_count: number; unexplained_dollars: string }>(
      `/api/routing/${migrationId}/run`,
      { method: 'POST' }
    ),
  getQueue: (migrationId: string, tier?: number, status?: string) => {
    let url = `/api/review/${migrationId}/queue?`;
    if (tier !== undefined) url += `tier=${tier}&`;
    if (status) url += `status=${status}&`;
    return apiRequest<ReviewQueueResponse>(url);
  },
  decide: (reviewId: string, decision: ReviewDecision) =>
    apiRequest<{ status: string; unexplained_dollars: string }>(
      `/api/review/${reviewId}/decide`,
      { method: 'POST', body: JSON.stringify(decision) },
    ),
};

export const migrationApi = {
  getHealth: () => apiRequest<{ demo_mode: boolean }>('/health'),
  getStatus: (migrationId: string) =>
    apiRequest<MigrationStatus>(`/api/migrations/${migrationId}/status`),
};

export const reportApi = {
  preview: (id: string) => apiRequest<ReportPreview>(`/api/report/${id}/preview`),
  signoff: (id: string, name: string) => apiRequest<ReportSignoff>(`/api/export/${id}/signoff`, {
    method: 'POST',
    body: JSON.stringify({ controller_name: name, attested: true }),
  }),
  download: async (url: string, filename: string) => {
    const response = await fetch(`${BASE_URL}${url}`, { credentials: 'include' });
    if (!response.ok) throw new Error('The signed file could not be downloaded.');
    const fileUrl = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href = fileUrl;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(fileUrl), 1000);
  },
  wipe: (id: string) => apiRequest<{ status: 'WIPED' }>(`/api/workspace/${id}/wipe`, {
    method: 'POST',
    body: JSON.stringify({ download_confirmed: true }),
  }),
};

export const evaluationApi = {
  get: (migrationId: string) => apiRequest<EvaluationResult>(`/api/evaluate/${migrationId}`),
};
