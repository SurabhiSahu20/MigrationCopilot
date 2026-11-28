import {
  RoleType,
  User,
  UploadResponse,
  MigrationStatus,
  ProfileResponse,
  MappingResponse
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

export const migrationApi = {
  getStatus: (migrationId: string) =>
    apiRequest<MigrationStatus>(`/api/migrations/${migrationId}/status`),
};
