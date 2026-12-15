import {
  RoleType,
  User,
  UploadResponse,
  MigrationStatus,
  ProfileResponse,
  MappingResponse,
  MappingTransformPreview,
  ColumnSuggestion,
  DecisionPreview,
  DraftNoteRequest,
  DecisionNoteDraft,
  Investigation,
  ValidationResponse,
  DedupResponse,
  EvaluationResult,
  ReportPreview,
  ReportSignoff,
  DomainsOverviewResponse,
  DomainSignoffResponse,
  DomainClassificationResponse,
  ConfirmDomainsResponse,
  ReassignClassificationRequest,
  ReviewDecision,
  ReviewAssistance,
  ReviewQueueResponse,
  DedupClustersResponse,
  LoginRequest,
  LoginResponse,
  ResolveQuarantineRequest,
  ReviewDecisionResponse,
  RoutingResponse,
  SignoffRequest,
  StatusResponse,
  UpdateProposalRequest,
  WipeRequest,
  WipeResponse,
} from './types';

let csrfToken = "";

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';

export async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${BASE_URL}${endpoint}`;
  const headers = new Headers(options.headers || {});
  
  if (!(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  if (csrfToken && !['GET', 'HEAD'].includes(options.method ?? 'GET')) headers.set('X-CSRF-Token', csrfToken);

  const res = await fetch(url, {
    ...options,
    headers,
    credentials: 'include', // Includes HttpOnly signed session cookies
  });

  if (!res.ok) {
    const body = await res.text();
    let errorDetail = res.statusText || `Request failed (HTTP ${res.status})`;
    if (body && res.headers.get('Content-Type')?.includes('json')) {
      try {
        const response = JSON.parse(body);
        errorDetail = Array.isArray(response.detail)
          ? response.detail.map((issue: { msg: string }) => issue.msg).join(' ')
          : typeof response.detail === 'string' ? response.detail : errorDetail;
      } catch {
        // Keep the HTTP status when a proxy sends an invalid JSON error body.
      }
    } else if (body && !res.headers.get('Content-Type')?.includes('html')) {
      errorDetail = body;
    }
    const error = new Error(errorDetail);
    (error as any).status = res.status;
    if (res.status === 404 && typeof window !== 'undefined') {
      const activeMigration = window.localStorage.getItem('active_migration_id');
      if (activeMigration && endpoint.includes(activeMigration)) {
        window.dispatchEvent(new CustomEvent('migration:workspace-expired', { detail: { migrationId: activeMigration } }));
      }
    }
    throw error;
  }

  const receivedCsrf = res.headers.get("X-CSRF-Token");
  if (receivedCsrf) csrfToken = receivedCsrf;
  return res.json();
}

export const authApi = {
  login: (role: RoleType | undefined, password: string, username?: string) =>
    apiRequest<LoginResponse>(
      '/api/auth/login',
      {
        method: 'POST',
        body: JSON.stringify({ role, password, username } satisfies LoginRequest),
      }
    ),
  logout: async () => {
    const response = await apiRequest<StatusResponse>('/api/auth/logout', { method: 'POST' });
    csrfToken = '';
    return response;
  },
  me: () => apiRequest<User>('/api/auth/me'),
};

export const uploadApi = {
  listOwnWorkspaces: () => apiRequest<string[]>('/api/workspace/mine'),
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
  preview: (migrationId: string, proposalId: string) =>
    apiRequest<MappingTransformPreview>(`/api/mapping/${migrationId}/proposal/${proposalId}/preview`),
  confirmProposal: (migrationId: string, proposalId: string) =>
    apiRequest<StatusResponse>(`/api/mapping/${migrationId}/proposal/${proposalId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: 'confirmed' } satisfies UpdateProposalRequest),
    }),
  confirmAllHighConfidence: (migrationId: string) =>
    apiRequest<StatusResponse>(`/api/mapping/${migrationId}/confirm-all`, { method: 'POST' }),
  resolveQuarantine: (
    migrationId: string,
    quarantineId: string,
    action: ResolveQuarantineRequest['action'],
    targetTable?: string,
    targetColumn?: string,
    customColumn?: string
  ) =>
    apiRequest<StatusResponse>(`/api/mapping/${migrationId}/quarantine/${quarantineId}`, {
      method: 'PATCH',
      body: JSON.stringify({ action, target_table: targetTable, target_column: targetColumn, custom_column: customColumn } satisfies ResolveQuarantineRequest),
    }),
  suggestQuarantine: (migrationId: string, quarantineId: string) =>
    apiRequest<ColumnSuggestion>(`/api/mapping/${migrationId}/quarantine/${quarantineId}/suggest`, {
      method: 'POST',
    }),
};

export const validationApi = {
  runValidation: (migrationId: string) =>
    apiRequest<ValidationResponse>(`/api/validation/${migrationId}/run`, { method: 'POST' }),
  getFindings: (migrationId: string, tier?: number, ruleId?: string, domain?: string) => {
    const params = new URLSearchParams();
    if (tier !== undefined) params.set('tier', String(tier));
    if (ruleId) params.set('rule_id', ruleId);
    if (domain && domain !== 'all') params.set('domain', domain);
    const qs = params.toString();
    return apiRequest<ValidationResponse>(`/api/validation/${migrationId}/findings${qs ? `?${qs}` : ''}`);
  },
};

export const domainsApi = {
  list: (migrationId: string) =>
    apiRequest<DomainsOverviewResponse>(`/api/domains/${migrationId}`),
  getClassification: (migrationId: string) =>
    apiRequest<DomainClassificationResponse>(`/api/domains/${migrationId}/classification`),
  reassignClassification: (
    migrationId: string,
    classificationId: string,
    rawTable: string,
    reason?: string
  ) =>
    apiRequest<DomainClassificationResponse>(
      `/api/domains/${migrationId}/classification/${classificationId}`,
      {
        method: 'PATCH',
        body: JSON.stringify(
          (reason ? { raw_table: rawTable, reason } : { raw_table: rawTable }) satisfies ReassignClassificationRequest
        ),
      }
    ),
  confirm: (migrationId: string) =>
    apiRequest<ConfirmDomainsResponse>(`/api/domains/${migrationId}/confirm`, {
      method: 'POST',
    }),
  unconfirm: (migrationId: string) =>
    apiRequest<DomainClassificationResponse>(`/api/domains/${migrationId}/unconfirm`, {
      method: 'POST',
    }),
  signoff: (migrationId: string, domain: string) =>
    apiRequest<DomainSignoffResponse>(`/api/domains/${migrationId}/${domain}/signoff`, {
      method: 'POST',
      body: JSON.stringify({ attested: true }),
    }),
};

export const dedupApi = {
  runDedup: (migrationId: string) =>
    apiRequest<DedupResponse>(`/api/dedup/${migrationId}/run`, { method: 'POST' }),
  getClusters: (migrationId: string, tier?: number) => {
    const url = tier !== undefined ? `/api/dedup/${migrationId}/clusters?tier=${tier}` : `/api/dedup/${migrationId}/clusters`;
    return apiRequest<DedupClustersResponse>(url);
  },

};

export const reviewApi = {
  runRouting: (migrationId: string) =>
    apiRequest<RoutingResponse>(
      `/api/routing/${migrationId}/run`,
      { method: 'POST' }
    ),
  getQueue: (migrationId: string, tier?: number, status?: string, domain?: string) => {
    const params = new URLSearchParams();
    if (tier !== undefined) params.set('tier', String(tier));
    if (status) params.set('status', status);
    if (domain && domain !== 'all') params.set('domain', domain);
    const qs = params.toString();
    return apiRequest<ReviewQueueResponse>(`/api/review/${migrationId}/queue${qs ? `?${qs}` : ''}`);
  },
  investigate: (migrationId: string, domain: string) =>
    apiRequest<Investigation>(`/api/review/${migrationId}/investigate${domain === 'all' ? '' : `?domain=${encodeURIComponent(domain)}`}`,
      { method: 'POST' }),
  preview: (migrationId: string, reviewId: string, decision: ReviewDecision) =>
    apiRequest<DecisionPreview>(`/api/review/${migrationId}/${reviewId}/preview`,
      { method: 'POST', body: JSON.stringify(decision) }),
  assist: (migrationId: string, reviewId: string) =>
    apiRequest<ReviewAssistance>(`/api/review/${migrationId}/${reviewId}/assist`, { method: 'POST' }),
  draftNote: (migrationId: string, reviewId: string, req: DraftNoteRequest) =>
    apiRequest<DecisionNoteDraft>(`/api/review/${migrationId}/${reviewId}/draft-note`, {
      method: 'POST',
      body: JSON.stringify(req),
    }),
  decide: (reviewId: string, decision: ReviewDecision) =>
    apiRequest<ReviewDecisionResponse>(
      `/api/review/${reviewId}/decide`,
      { method: 'POST', body: JSON.stringify(decision) },
    ),
};

export const migrationApi = {
  getHealth: async () => {
    try {
      return await apiRequest<{demo_mode: boolean}>('/api/auth/config');
    } catch (error) {
      const loopback = ['localhost', '127.0.0.1', '[::1]'];
      if (!import.meta.env.DEV || (error as { status?: number }).status !== 404 ||
          !loopback.includes(window.location.hostname) || !loopback.includes(new URL(BASE_URL, window.location.origin).hostname)) {
        throw error;
      }
      // Older local demos keep auth mode on /health. Preserve their in-memory workspace.
      const health = await apiRequest<{demo_mode?: boolean; app_env?: string}>('/health');
      return { demo_mode: health.demo_mode === true && health.app_env === 'development' };
    }
  },
  getStatus: (migrationId: string) =>
    apiRequest<MigrationStatus>(`/api/migrations/${migrationId}/status`),
};

export const reportApi = {
  preview: (id: string) => apiRequest<ReportPreview>(`/api/report/${id}/preview`),
  signoff: (id: string, name: string) => apiRequest<ReportSignoff>(`/api/export/${id}/signoff`, {
    method: 'POST',
    body: JSON.stringify({ controller_name: name, attested: true } satisfies SignoffRequest),
  }),
  download: async (url: string, filename: string) => {
    const response = await fetch(`${BASE_URL}${url}`, { credentials: 'include', headers: { 'X-CSRF-Token': csrfToken } });
    if (!response.ok) throw new Error('The signed file could not be downloaded.');
    const fileUrl = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href = fileUrl;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(fileUrl), 1000);
  },
  wipe: (id: string) => apiRequest<WipeResponse>(`/api/workspace/${id}/wipe`, {
    method: 'POST',
    body: JSON.stringify({ download_confirmed: true } satisfies WipeRequest),
  }),
};

export const evaluationApi = {
  get: (migrationId: string) => apiRequest<EvaluationResult>(`/api/evaluate/${migrationId}`),
};
