"""FastAPI response schemas shared with the generated TypeScript client."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.services.masking import MaskedTableProfile


class APIResponse(BaseModel):
    # Some routes include additional diagnostics used by API and audit callers.
    model_config = ConfigDict(extra="allow")


class StatusResponse(APIResponse):
    status: str


class HealthResponse(StatusResponse):
    demo_mode: bool
    ai_mode: Literal["live", "recorded", "cached", "fuzzy"]
    app_env: str
    anthropic_model: str
    ai_provider: Literal["anthropic", "gemini"]
    ai_model: str


class MigrationStatus(StatusResponse):
    migration_id: str
    current_step: int
    stale_from_step: int | None
    unexplained_dollars: str
    unexplained_dollars_decimal: str
    tier3_pending_count: int
    privacy_wall_active: bool


class StagedTableInfo(APIResponse):
    table_name: str
    row_count: int
    columns: list[str]


class UploadResponse(APIResponse):
    migration_id: str
    tables: list[StagedTableInfo]


class OutboundMappingRequest(APIResponse):
    legacy_table: str
    turn: int
    request: dict[str, Any]


class MappingRunEvent(APIResponse):
    legacy_table: str
    mode: str
    turn: int
    revision_count: int
    request_hash: str | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float | None
    stop_reason: str | None
    fallback_reason: str | None
    error_class: str | None


class ProfileResponse(APIResponse):
    migration_id: str
    tables: list[MaskedTableProfile]
    pii_firewall_verified: bool
    raw_pii_tokens_guarded: int
    inspected_by: str
    outbound_ai_payload_preview: list[MaskedTableProfile]
    outbound_requests: list[OutboundMappingRequest]
    mapping_runs: list[MappingRunEvent]


class MappingProposal(APIResponse):
    proposal_id: str
    legacy_table: str
    legacy_column: str
    target_table: str
    target_column: str
    confidence: float
    reasoning: str
    transform_hint: str
    status: str


class QuarantinedColumn(APIResponse):
    quarantine_id: str
    legacy_table: str
    legacy_column: str
    reason: str
    sample_pattern: str | None
    null_rate: float | None = None
    resolution_status: str
    resolved_target: str | None = None


class MappingResponse(APIResponse):
    migration_id: str
    proposals: list[MappingProposal]
    quarantined: list[QuarantinedColumn]
    mapping_mode: Literal["cached", "fuzzy", "fallback", "mixed", "live", "recorded"] | None
    ai_fallback_mode: bool
    total_mapped: int | None = None
    total_quarantined: int | None = None
    count_mapped: int | None = None
    count_quarantined: int | None = None


class ValidationFinding(APIResponse):
    finding_id: str
    migration_id: str
    rule_id: str
    severity: str
    tier: int
    touches_money: bool
    entity_table: str
    record_ref: str
    legacy_value: str | None
    expected_value: str | None
    delta_amount: str
    message: str
    created_at: str | None = None


class ValidationSummary(APIResponse):
    tier1_clean_records: int
    tier2_warning_count: int
    tier3_critical_count: int
    total_findings: int
    unexplained_dollars: str


class ValidationResponse(APIResponse):
    migration_id: str
    summary: ValidationSummary
    findings: list[ValidationFinding]
    count: int | None = None


class DedupMember(APIResponse):
    source_table: str
    legacy_id: str
    match_score: float
    status: str


class DedupCluster(APIResponse):
    unified_id: str
    name: str
    email: str | None
    phone: str | None
    address: str | None
    customer_deposit: str | None
    balance_due: str | None
    source_departments: str
    tier: int
    member_count: int
    score: float
    touches_money: bool
    sources: list[DedupMember]


class DedupClustersResponse(APIResponse):
    migration_id: str
    cluster_count: int
    clusters: list[DedupCluster]


class DedupResponse(APIResponse):
    migration_id: str
    total_source_records: int
    total_unified_customers: int
    clusters_formed: int
    tier2_clusters: int
    tier3_clusters: int
    post_unlinked_open_ros: int


class RoutingResponse(APIResponse):
    migration_id: str
    tier1_auto_applied_count: int
    tier2_queue_count: int
    tier3_queue_count: int
    unexplained_dollars: str


class ReviewDecisionResponse(StatusResponse):
    unexplained_dollars: str


class AutoAppliedRecord(APIResponse):
    record_ref: str
    entity_table: str
    legacy_amount: str
    verified_amount: str


class ReviewItem(APIResponse):
    review_id: str
    migration_id: str
    tier: Literal[1, 2, 3]
    item_type: str
    entity_table: str
    record_ref: str
    rule_id: str | None
    touches_money: bool
    legacy_payload: dict[str, Any]
    proposed_payload: dict[str, Any]
    dollar_delta: str
    status: Literal["PENDING", "APPROVED", "REJECTED", "SUPERSEDED"]
    reviewer_id: str | None
    reviewer_role: str | None
    decision: str | None
    decision_note: str | None
    decided_at: str | None


class ReviewQueueResponse(APIResponse):
    migration_id: str
    count: int
    unexplained_dollars: str
    tier3_pending_count: int
    items: list[ReviewItem]
    auto_applied: list[AutoAppliedRecord]


class ControlTotal(APIResponse):
    field: str
    legacy_total: str
    verified_total: str
    approved_adjustments: str
    explicitly_excluded_dollars: str
    unexplained_dollars: str
    unexplained_absolute: str


class ControlBlocker(APIResponse):
    code: str
    record_ref: str | None = None
    table: str | None = None
    field: str | None = None
    fields: list[str] | None = None


class ReconciliationSummary(APIResponse):
    control_totals: list[ControlTotal]
    unexplained_dollars: str
    tier3_pending_count: int
    blockers: list[ControlBlocker]
    can_release: bool


class ReportSignoff(APIResponse):
    controller_name: str
    signed_by_role: str
    signed_at_utc: str
    manifest_sha256: str
    signature_hex: str
    download_urls: dict[Literal["bundle", "pdf", "json"], str]


class ReportLineage(APIResponse):
    unified_customer_id: str
    legacy_source_table: str
    legacy_customer_id: str
    match_score: float
    status: str


class ReportQuarantine(APIResponse):
    legacy_table: str
    legacy_column: str
    fill_rate: float
    resolution_status: str
    reason: str


class ReportDecision(APIResponse):
    entity_table: str
    record_ref: str
    rule_id: str | None
    tier: int
    status: str
    decision_note: str | None


class FinancialExclusion(APIResponse):
    entity_table: str
    record_ref: str
    field: str
    amount: str


class ReportExceptions(APIResponse):
    narrative: str | None = None
    quarantined_fields: list[ReportQuarantine]
    decisions: list[ReportDecision]
    financial_exclusions: list[FinancialExclusion]
    void_order_count: int


class ReportPreview(APIResponse):
    control_totals: ReconciliationSummary
    merge_lineage: list[ReportLineage]
    quarantined_fields_and_exceptions: ReportExceptions
    signoff: ReportSignoff | None
    downloaded: bool
    wiped: bool


class EvaluationClassification(APIResponse):
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float


class EvaluationRule(EvaluationClassification):
    rule_id: str


class EvaluationControl(APIResponse):
    total: int
    passed: int


class EvaluationFault(EvaluationClassification):
    by_rule: list[EvaluationRule]
    check_digit_x_controls: EvaluationControl


class EvaluationDedup(EvaluationClassification):
    same_surname_phone_controls: EvaluationControl


class EvaluationDataset(APIResponse):
    seed: int
    total_records: int


class EvaluationMismatch(APIResponse):
    legacy_table: str
    legacy_column: str


class EvaluationMapping(APIResponse):
    correct_fields: int
    expected_fields: int
    unexpected_fields: int
    mismatches: list[EvaluationMismatch]


EvaluationMetric = Literal["mapping_accuracy", "precision", "recall", "dedup_f1"]


class EvaluationResult(APIResponse):
    migration_id: str
    dataset: EvaluationDataset
    mapping_mode: Literal["cached", "fuzzy", "fallback", "mixed", "live", "recorded"]
    mapping_accuracy: float
    precision: float
    recall: float
    dedup_f1: float
    targets: dict[EvaluationMetric, float]
    meets_targets: dict[EvaluationMetric, bool]
    mapping: EvaluationMapping
    fault_detection: EvaluationFault
    deduplication: EvaluationDedup


class WipeResponse(APIResponse):
    status: Literal["WIPED"]
    migration_id: str
