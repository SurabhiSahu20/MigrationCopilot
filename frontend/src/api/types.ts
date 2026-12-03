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

export interface OutboundMappingRequest {
  legacy_table: string;
  turn: number;
  request: Record<string, unknown>;
}

export interface ProfileResponse {
  migration_id: string;
  tables: MaskedTableProfile[];
  pii_firewall_verified: boolean;
  raw_pii_tokens_guarded: number;
  inspected_by: string;
  outbound_ai_payload_preview: MaskedTableProfile[];
  outbound_requests: OutboundMappingRequest[];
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

export interface ValidationFinding {
  finding_id: string;
  migration_id: string;
  rule_id: string;
  severity: string;
  tier: number;
  touches_money: boolean;
  entity_table: string;
  record_ref: string;
  legacy_value: string;
  expected_value: string;
  delta_amount: string;
  message: string;
  created_at: string;
}

export interface ValidationSummary {
  tier1_clean_records: number;
  tier2_warning_count: number;
  tier3_critical_count: number;
  total_findings: number;
  unexplained_dollars: string;
}

export interface ValidationResponse {
  migration_id: string;
  summary: ValidationSummary;
  findings: ValidationFinding[];
  count?: number;
}

export interface DedupMember {
  source_table: string;
  legacy_id: string;
  dept?: string;
  fname?: string;
  lname?: string;
  email?: string;
  phone?: string;
  address?: string;
  deposit?: number;
  balance?: number;
  match_score?: number;
  status?: string;
}

export interface DedupCluster {
  unified_id: string;
  name: string;
  email: string;
  phone: string;
  address: string;
  customer_deposit: string | null;
  balance_due: string | null;
  source_departments: string;
  tier: number;
  member_count: number;
  score: number;
  touches_money: boolean;
  sources: DedupMember[];
}

export interface DedupResponse {
  migration_id: string;
  total_source_records: number;
  total_unified_customers: number;
  clusters_formed: number;
  tier2_clusters: number;
  tier3_clusters: number;
  post_unlinked_open_ros: number;
}

export interface ReviewDecision {
  decision: 'APPROVED' | 'REJECTED';
  note: string;
  resolved_amount?: string;
  action_type?: string;
  account_code?: string;
}

export interface AutoAppliedRecord {
  record_ref: string;
  entity_table: string;
  legacy_amount: string;
  verified_amount: string;
}

export interface ReviewItem {
  review_id: string;
  migration_id: string;
  tier: 1 | 2 | 3;
  item_type: string;
  entity_table: string;
  record_ref: string;
  rule_id: string | null;
  touches_money: boolean;
  legacy_payload: any;
  proposed_payload: any;
  dollar_delta: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED';
  reviewer_id?: string;
  reviewer_role?: string;
  decision?: string;
  decision_note?: string;
  decided_at?: string;
}

export interface ReviewQueueResponse {
  migration_id: string;
  count: number;
  unexplained_dollars: string;
  tier3_pending_count: number;
  items: ReviewItem[];
  auto_applied: AutoAppliedRecord[];
}

export interface MigrationStatus {
  migration_id: string;
  current_step: number;
  stale_from_step: number | null;
  status: string;
  unexplained_dollars: string;
  unexplained_dollars_decimal: string;
  tier3_pending_count: number;
  privacy_wall_active: boolean;
}

export interface ControlTotal {
  field: string;
  legacy_total: string;
  verified_total: string;
  approved_adjustments: string;
  explicitly_excluded_dollars: string;
  unexplained_dollars: string;
  unexplained_absolute: string;
}

export interface ReconciliationSummary {
  control_totals: ControlTotal[];
  unexplained_dollars: string;
  tier3_pending_count: number;
  blockers: { code: string; record_ref?: string; table?: string; field?: string; fields?: string[] }[];
  can_release: boolean;
}

export interface ReportSignoff {
  controller_name: string;
  signed_by_role: string;
  signed_at_utc: string;
  manifest_sha256: string;
  signature_hex: string;
  download_urls: Record<'bundle' | 'pdf' | 'json', string>;
}

export interface ReportPreview {
  control_totals: ReconciliationSummary;
  merge_lineage: {
    unified_customer_id: string;
    legacy_source_table: string;
    legacy_customer_id: string;
    match_score: number;
    status: string;
  }[];
  quarantined_fields_and_exceptions: {
    quarantined_fields: {
      legacy_table: string;
      legacy_column: string;
      fill_rate: number;
      resolution_status: string;
      reason: string;
    }[];
    decisions: {
      entity_table: string;
      record_ref: string;
      rule_id: string | null;
      tier: number;
      status: string;
      decision_note: string | null;
    }[];
    financial_exclusions: { entity_table: string; record_ref: string; field: string; amount: string }[];
    void_order_count: number;
  };
  signoff: ReportSignoff | null;
  downloaded: boolean;
  wiped: boolean;
}

export type EvaluationMetric = 'mapping_accuracy' | 'precision' | 'recall' | 'dedup_f1';

interface ClassificationMetrics {
  true_positives: number;
  false_positives: number;
  false_negatives: number;
  precision: number;
  recall: number;
  f1: number;
}

export interface EvaluationResult extends Record<EvaluationMetric, number> {
  migration_id: string;
  dataset: { seed: number; total_records: number };
  mapping_mode: 'cached' | 'fallback' | 'mixed' | 'live';
  targets: Record<EvaluationMetric, number>;
  meets_targets: Record<EvaluationMetric, boolean>;
  mapping: {
    correct_fields: number;
    expected_fields: number;
    unexpected_fields: number;
    mismatches: { legacy_table: string; legacy_column: string }[];
  };
  fault_detection: ClassificationMetrics & {
    by_rule: (ClassificationMetrics & { rule_id: string })[];
    check_digit_x_controls: { total: number; passed: number };
  };
  deduplication: ClassificationMetrics & {
    same_surname_phone_controls: { total: number; passed: number };
  };
}
