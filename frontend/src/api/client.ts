import { RoleType, User, UploadResponse, MigrationStatus, ProfileResponse } from './types';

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

export const migrationApi = {
  getStatus: (migrationId: string) =>
    apiRequest<MigrationStatus>(`/api/migrations/${migrationId}/status`),
};
