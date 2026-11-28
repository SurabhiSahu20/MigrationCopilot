export type RoleType = 'admin' | 'controller' | 'specialist' | 'viewer';

export interface User {
  user_id: string;
  username: string;
  display_name: string;
  role: RoleType;
}

export interface StagedTableInfo {
  table_name: string;
  row_count: number;
  columns: string[];
}

export interface UploadResponse {
  migration_id: string;
  tables: StagedTableInfo[];
}

export interface MigrationStatus {
  migration_id: string;
  current_step: number;
  stale_from_step: number | null;
  status: string;
  unexplained_dollars: number;
  tier3_pending_count: number;
  privacy_wall_active: boolean;
}
