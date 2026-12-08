"""FastAPI response schemas shared with the generated TypeScript client."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.services.duplicate_adjudicator import DuplicatePairAdvice
from app.services.masking import MaskedTableProfile


class APIResponse(BaseModel):
    # Some routes include additional diagnostics used by API and audit callers.
    model_config = ConfigDict(extra="allow")


class StatusResponse(APIResponse):
    status: str


class HealthResponse(StatusResponse):
    pass

class MigrationStatus(StatusResponse):
    migration_id: str
    current_step: int
    stale_from_step: int | None
    unexplained_dollars: str
    unexplained_dollars_decimal: str
    tier3_pending_count: int
    privacy_wall_active: bool
    live_ai_available: bool = False
    ai_provider: Literal["anthropic", "gemini"] | None = None
    domains_confirmed: bool = False
    active_domains: list[str] = []


class StagedTableInfo(APIResponse):
    table_name: str
    row_count: int
    columns: list[str]


class ClassificationCandidate(APIResponse):
    raw_table: str
    domain: str
    score: float
    matched_id_headers: list[str]
    matched_required: list[str]
    matched_alias_headers: list[str]
    missing_required: list[str]


class SourceClassification(APIResponse):
    classification_id: str
    migration_id: str
    file_name: str
    staging_table: str
    detected_raw_table: str | None = None
    detected_domain: str | None = None
    score: float | None = None
    verdict: Literal["DETECTED", "AMBIGUOUS", "UNRECOGNIZED"]
    candidates: list[ClassificationCandidate] = []
    suggested_raw_table: str | None = None
    missing_required: list[str] = []
    collision: bool = False
    assigned_raw_table: str | None = None
    method: Literal["header_vocab", "explicit_assignment", "human_override"]
    row_count: int


class UploadResponse(APIResponse):
    migration_id: str
    tables: list[StagedTableInfo]
    warnings: list[str] = []
    classifications: list[SourceClassification] = []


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
    lexical_resolved_count: int | None = None
    ai_resolved_count: int | None = None
    columns_sent_to_ai: int | None = None
    skipped_ai_call: bool | None = None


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
    source: Literal["lexical", "ai", "fallback"] = "ai"
    status: str
    requires_explicit_confirmation: bool = False


class MappingTransformPreview(APIResponse):
    targets: list[str]
    sampled: int
    changed: int
    failed: int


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
    domain: str = "core"
    related_domains: list[str] = []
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
    advice: list[DuplicatePairAdvice] = []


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
    domain: str = "core"
    related_domains: list[str] = []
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
    unsigned_domains: list[str] = []
    can_release: bool


class ReportSignoff(APIResponse):
    signature_algorithm: Literal["ed25519"]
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


class DomainRecordCounts(APIResponse):
    sources: dict[str, int]
    targets: dict[str, int]
    total_source_rows: int
    total_target_rows: int


class DomainFindingsSummary(APIResponse):
    tier1: int
    tier2: int
    tier3: int
    info: int = 0
    total: int


class DomainSignoffStamp(APIResponse):
    domain: str
    signed_by_user: str
    signed_by_role: str
    domain_manifest_sha256: str
    signed_at_utc: str


class DomainStatusCard(APIResponse):
    name: str
    display_name: str
    depth: str
    depends_on: list[str]
    active: bool
    signoff_roles: list[str]
    can_user_sign: bool
    has_money_fields: bool = False
    rows_loaded: int
    record_counts: DomainRecordCounts
    findings_by_tier: DomainFindingsSummary
    pending_tier3: int
    control_totals: list[ControlTotal]
    unexplained_dollars: str
    blockers: list[ControlBlocker]
    can_sign: bool
    signed: bool
    signoff: DomainSignoffStamp | None = None


class CrossDomainCounts(APIResponse):
    tier2: int
    tier3: int
    info: int


class CrossDomainOverview(APIResponse):
    findings_by_tier: CrossDomainCounts
    findings_count: int
    skipped_count: int
    pending_tier3: int
    can_release: bool


class DomainsOverviewResponse(APIResponse):
    migration_id: str
    domains: list[DomainStatusCard]
    cross_domain: CrossDomainOverview
    all_active_domains_signed: bool


class DomainSignoffResponse(DomainSignoffStamp):
    migration_id: str
    display_name: str
    superseded: bool = False


class ExcludedSourceFile(APIResponse):
    classification_id: str
    file_name: str
    detected_raw_table: str | None = None
    detected_domain: str | None = None
    row_count: int
    exclude_reason: str | None = None


class AvailableSourceTarget(APIResponse):
    raw_table: str
    domain: str
    display_name: str
    target_table: str


class DomainRulePlanEntry(APIResponse):
    domain: str
    display_name: str
    active: bool
    reason: Literal["source_assigned", "dependency", "not_present"]
    assigned_tables: list[str] = []
    rule_ids: list[str] = []
    skipped_rule_ids: list[str] = []
    control_totals: list[str] = []
    signoff_roles: list[str] = []
    requires_money_approval: bool = False


class CrossDomainRulePlanEntry(APIResponse):
    rule_id: str
    related_domains: list[str] = []
    will_run: bool
    reason: str


class RulePlanPreview(APIResponse):
    active_domains: list[str] = []
    domains: list[DomainRulePlanEntry] = []
    cross_domain_rules: list[CrossDomainRulePlanEntry] = []
    warnings: list[str] = []
    total_active_rules: int = 0
    total_active_cross_domain_rules: int = 0


class DomainClassificationResponse(APIResponse):
    migration_id: str
    domains_confirmed: bool
    active_domains: list[str] = []
    domains_confirmed_by: str | None = None
    domains_confirmed_at: str | None = None
    can_confirm: bool
    unassigned_count: int
    collision_count: int
    files: list[SourceClassification] = []
    excluded_files: list[ExcludedSourceFile] = []
    available_targets: list[AvailableSourceTarget] = []
    rule_plan: RulePlanPreview


class ConfirmDomainsResponse(APIResponse):
    migration_id: str
    domains_confirmed: bool
    active_domains: list[str] = []
    domains_confirmed_by: str
    domains_confirmed_at: str
    warnings: list[str] = []
    rule_plan: RulePlanPreview


class DomainReportSection(APIResponse):
    control_totals: list[ControlTotal]
    unexplained_dollars: str
    record_counts: DomainRecordCounts
    findings_summary: DomainFindingsSummary
    decisions: list[ReportDecision]
    signoff: DomainSignoffStamp | None = None


class CrossDomainFinding(APIResponse):
    rule_id: str
    related_domains: list[str] = []
    severity: str
    tier: int
    touches_money: bool
    entity_table: str
    record_ref: str
    legacy_value: str | None = None
    expected_value: str | None = None
    delta_amount: str
    message: str


class CrossDomainDecision(APIResponse):
    record_ref: str
    entity_table: str
    rule_id: str | None = None
    related_domains: list[str] = []
    tier: int
    status: str
    decision_note: str | None = None
    reviewer_role: str | None = None
    decided_at: str | None = None


class CrossDomainReportSection(APIResponse):
    findings: list[CrossDomainFinding]
    decisions: list[CrossDomainDecision]


class ReportPreview(APIResponse):
    summary_only: bool = False
    control_totals: ReconciliationSummary
    merge_lineage: list[ReportLineage]
    quarantined_fields_and_exceptions: ReportExceptions
    domains: dict[str, DomainReportSection] = {}
    cross_domain: CrossDomainReportSection | None = None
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
    by_domain: dict[str, EvaluationClassification] = {}
    cross_domain: EvaluationClassification | None = None
    check_digit_x_controls: EvaluationControl
    xd_hard_negative_controls: EvaluationControl | None = None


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
