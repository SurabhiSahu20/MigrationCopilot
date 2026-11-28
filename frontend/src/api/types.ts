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

export interface MaskedColumnProfile {
  column_name: string;
  inferred_type: string;
  null_rate: number;
  distinct_ratio: number;
  min_length: number;
  max_length: number;
  masked_sample_patterns: string[];
}

export interface MaskedTableProfile {
  table_name: string;
  row_count: number;
  columns: MaskedColumnProfile[];
}

export interface ProfileResponse {
  migration_id: string;
  tables: MaskedTableProfile[];
  pii_firewall_verified: boolean;
  raw_pii_tokens_guarded: number;
  inspected_by: string;
  outbound_ai_payload_preview: any;
}

export interface MappingProposal {
  proposal_id: string;
  legacy_table: string;
  legacy_column: string;
  target_table: string;
  target_column: string;
  confidence: number;
  reasoning: string;
  transform_hint: string;
  status: string;
}

export interface QuarantinedColumn {
  quarantine_id: string;
  legacy_table: string;
  legacy_column: string;
  reason: string;
  sample_pattern: string;
  null_rate: number;
  resolution_status: string;
  resolved_target?: string;
}

export interface MappingResponse {
  migration_id: string;
  proposals: MappingProposal[];
  quarantined: QuarantinedColumn[];
  ai_fallback_mode?: boolean;
  total_mapped?: number;
  total_quarantined?: number;
  count_mapped?: number;
  count_quarantined?: number;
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
