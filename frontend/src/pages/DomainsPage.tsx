import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileSpreadsheet,
  GitCompareArrows,
  Layers,
  Loader2,
  LockOpen,
  RefreshCw,
  ShieldCheck,
  Sliders,
} from 'lucide-react';
import { domainsApi } from '../api/client';
import {
  DomainClassificationResponse,
  DomainStatusCard,
  DomainsOverviewResponse,
  SourceClassification,
} from '../api/types';
import { formatDollars } from '../components/ControlTotalsTable';
import { DomainBadge } from '../components/DomainBadge';
import { useMigration } from '../components/Layout';
import { useAuth } from '../context/AuthContext';

export const DomainsPage: React.FC = () => {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { migrationId, refreshStatus } = useMigration();
  const [overview, setOverview] = useState<DomainsOverviewResponse | null>(null);
  const [classification, setClassification] = useState<DomainClassificationResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [signingDomain, setSigningDomain] = useState<string | null>(null);
  const [busyFileId, setBusyFileId] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [unlocking, setUnlocking] = useState(false);
  const [confirmWarnings, setConfirmWarnings] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const canMutate = user?.role !== 'viewer';

  const loadDomains = useCallback(async () => {
    if (!migrationId) return;
    setLoading(true);
    setError(null);
    try {
      const [nextOverview, nextClassification] = await Promise.all([
        domainsApi.list(migrationId),
        domainsApi.getClassification(migrationId),
      ]);
      setOverview(nextOverview);
      setClassification(nextClassification);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to load domains overview.');
    } finally {
      setLoading(false);
    }
  }, [migrationId, user?.role]);

  useEffect(() => {
    void loadDomains();
  }, [loadDomains]);

  const handleDomainSignoff = async (domainName: string) => {
    if (!migrationId || signingDomain) return;
    setSigningDomain(domainName);
    setError(null);
    try {
      await domainsApi.signoff(migrationId, domainName);
      await Promise.all([loadDomains(), refreshStatus()]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : `Failed to sign off ${domainName}.`);
    } finally {
      setSigningDomain(null);
    }
  };

  const handleReassign = async (classificationId: string, rawTable: string) => {
    if (!migrationId || !rawTable || busyFileId) return;
    setBusyFileId(classificationId);
    setError(null);
    setConfirmWarnings([]);
    try {
      const updated = await domainsApi.reassignClassification(migrationId, classificationId, rawTable);
      setClassification(updated);
      const nextOverview = await domainsApi.list(migrationId);
      setOverview(nextOverview);
      await refreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Failed to update source table assignment.');
    } finally {
      setBusyFileId(null);
    }
  };

  const handleConfirmDomains = async () => {
    if (!migrationId || confirming) return;
    setConfirming(true);
    setError(null);
    try {
      const res = await domainsApi.confirm(migrationId);
      setConfirmWarnings(res.warnings ?? []);
      await Promise.all([loadDomains(), refreshStatus()]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to confirm domains.');
    } finally {
      setConfirming(false);
    }
  };

  const handleUnconfirmDomains = async () => {
    if (!migrationId || unlocking) return;
    setUnlocking(true);
    setError(null);
    setConfirmWarnings([]);
    try {
      const updated = await domainsApi.unconfirm(migrationId);
      setClassification(updated);
      const nextOverview = await domainsApi.list(migrationId);
      setOverview(nextOverview);
      await refreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to unlock domain confirmation.');
    } finally {
      setUnlocking(false);
    }
  };

  if (!migrationId) {
    return (
      <div className="mx-auto max-w-4xl space-y-4">
        <h1 className="text-2xl font-bold text-[#F1F5F9]">Domains Review &amp; Confirmation</h1>
        <p className="text-sm text-[#94A3B8]">
          Upload legacy exports or load the synthetic bundle to inspect header-detected domains and tune the rule plan.
        </p>
        <Link
          to="/upload"
          className="inline-flex items-center gap-2 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120] hover:bg-[#0D9488]"
        >
          <span>Go to Step 1: Ingest Files</span>
          <ArrowRight className="size-3.5" />
        </Link>
      </div>
    );
  }

  const allWarnings = Array.from(
    new Set([...(classification?.rule_plan?.warnings ?? []), ...confirmWarnings])
  );

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#14B8A6]">
            <Layers className="size-3.5" />
            <span>Step 2 of 8 · Detect, Confirm &amp; Sign-Off Domains</span>
          </div>
          <h1 className="text-2xl font-bold text-[#F1F5F9]">Domains Review, Rule Plan &amp; Sign-Offs</h1>
          <p className="mt-1 text-xs text-[#94A3B8]">
            Verify header-based file classification, assign ambiguous sources, preview the scoped rule plan, and confirm active domains before profiling.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadDomains()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded border border-[#243554] bg-[#192744] px-3 py-2 text-xs font-semibold text-[#F1F5F9] hover:border-[#14B8A6] disabled:opacity-50"
          >
            {loading ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
            <span>Refresh</span>
          </button>
          {canMutate && (!classification || classification.domains_confirmed) && (
            <Link
              to="/profile"
              className="inline-flex items-center gap-1.5 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120] hover:bg-[#0D9488]"
            >
              <span>Proceed to Profile &amp; Mask</span>
              <ArrowRight className="size-3.5" />
            </Link>
          )}
          <Link
            to="/report"
            className="inline-flex items-center gap-1.5 rounded border border-[#14B8A6]/40 bg-[#192744] px-3 py-2 text-xs font-semibold text-[#14B8A6] hover:bg-[#243554]"
          >
            <span>Report &amp; Sign-Off</span>
          </Link>
        </div>
      </header>

      {error && (
        <div role="alert" className="rounded-lg border border-[#EF4444]/40 bg-[#EF4444]/15 p-3 text-xs text-[#F87171]">
          {error}
        </div>
      )}

      {loading && !overview && (
        <div role="status" className="flex min-h-[260px] flex-col items-center justify-center gap-3">
          <Loader2 className="size-7 animate-spin text-[#14B8A6]" />
          <p className="text-xs text-[#94A3B8]">Loading domain packs and classifications...</p>
        </div>
      )}

      {classification && (
        <div className="space-y-6">
          <FileClassificationSection
            classification={classification}
            canMutate={canMutate}
            busyFileId={busyFileId}
            onReassign={handleReassign}
          />

          <RulePlanSection
            classification={classification}
            warnings={allWarnings}
            canMutate={canMutate}
            confirming={confirming}
            unlocking={unlocking}
            onConfirm={handleConfirmDomains}
            onUnconfirm={handleUnconfirmDomains}
            onProceed={() => navigate('/profile')}
          />
        </div>
      )}

      {overview && (
        <>
          <section aria-label="Domain pack cards" className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {overview.domains.map((pack) => (
              <DomainPackCard
                key={pack.name}
                pack={pack}
                signing={signingDomain === pack.name}
                onSignoff={() => void handleDomainSignoff(pack.name)}
              />
            ))}
          </section>

          <section
            aria-label="Cross-domain checks"
            className="rounded-xl border border-[#F472B6]/40 bg-[#111C33] p-5 shadow-lg"
          >
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <GitCompareArrows className="size-4 text-[#F9A8D4]" />
                  <h2 className="text-base font-bold text-[#F1F5F9]">Cross-Domain Reconciliation Checks</h2>
                  <DomainBadge domain="cross_domain" />
                </div>
                <p className="text-xs text-[#94A3B8]">
                  Deterministic checks spanning Inventory, Core master vehicles, Service repair orders, and General Ledger accounts.
                </p>
                <div className="flex flex-wrap gap-3 pt-1 text-xs font-mono">
                  <span className="text-[#FBBF24]">Tier 2: {overview.cross_domain.findings_by_tier.tier2}</span>
                  <span className="text-[#F87171]">Tier 3: {overview.cross_domain.findings_by_tier.tier3}</span>
                  <span className="text-[#94A3B8]">Skipped (INFO): {overview.cross_domain.skipped_count}</span>
                  <span className={overview.cross_domain.pending_tier3 > 0 ? 'text-[#F87171]' : 'text-[#4ADE80]'}>
                    Pending Tier 3: {overview.cross_domain.pending_tier3}
                  </span>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Link
                  to="/validation?domain=cross_domain"
                  className="inline-flex items-center gap-1.5 rounded border border-[#243554] bg-[#192744] px-3 py-2 text-xs font-semibold text-[#F1F5F9] hover:border-[#F472B6]"
                >
                  <span>View cross-domain findings</span>
                  <ArrowRight className="size-3.5" />
                </Link>
                <Link
                  to="/review-queue?domain=cross_domain"
                  className="inline-flex items-center gap-1.5 rounded border border-[#F472B6]/40 bg-[#F472B6]/10 px-3 py-2 text-xs font-semibold text-[#F9A8D4] hover:bg-[#F472B6]/20"
                >
                  <span>Open cross-domain queue</span>
                </Link>
              </div>
            </div>
          </section>
        </>
      )}
    </div>
  );
};

function verdictClasses(verdict: SourceClassification['verdict']): string {
  if (verdict === 'DETECTED') return 'border-[#22C55E]/40 bg-[#22C55E]/15 text-[#4ADE80]';
  if (verdict === 'AMBIGUOUS') return 'border-[#F59E0B]/40 bg-[#F59E0B]/15 text-[#FBBF24]';
  return 'border-[#EF4444]/40 bg-[#EF4444]/15 text-[#F87171]';
}

interface FileClassificationSectionProps {
  classification: DomainClassificationResponse;
  canMutate: boolean;
  busyFileId: string | null;
  onReassign: (classificationId: string, rawTable: string) => void;
}

const FileClassificationSection: React.FC<FileClassificationSectionProps> = ({
  classification,
  canMutate,
  busyFileId,
  onReassign,
}) => {
  const files = classification.files ?? [];
  const excluded = classification.excluded_files ?? [];
  const targets = classification.available_targets ?? [];

  return (
    <section
      aria-label="Uploaded file classifications"
      className="rounded-xl border border-[#243554] bg-[#111C33] p-5 shadow-lg space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#243554] pb-3">
        <div className="flex items-center gap-2">
          <FileSpreadsheet className="size-4 text-[#14B8A6]" />
          <h2 className="text-base font-bold text-[#F1F5F9]">Source File Classification &amp; Domain Assignment</h2>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
          <span className="rounded border border-[#243554] bg-[#192744] px-2 py-0.5 text-[#94A3B8]">
            {files.length} active file{files.length === 1 ? '' : 's'}
          </span>
          {classification.unassigned_count > 0 && (
            <span className="rounded border border-[#F59E0B]/40 bg-[#F59E0B]/15 px-2 py-0.5 text-[#FBBF24]">
              {classification.unassigned_count} needs review
            </span>
          )}
          {classification.collision_count > 0 && (
            <span className="rounded border border-[#EF4444]/40 bg-[#EF4444]/15 px-2 py-0.5 text-[#F87171]">
              {classification.collision_count} collision
            </span>
          )}
        </div>
      </div>

      {files.length === 0 ? (
        <p className="text-xs text-[#94A3B8]">No active source files remain. Re-upload at least one CSV or XLSX file.</p>
      ) : (
        <div className="space-y-3">
          {files.map((file) => {
            const topCandidate = file.candidates?.[0];
            const scorePct =
              file.score !== null && file.score !== undefined
                ? `${Math.round(file.score * 100)}%`
                : topCandidate
                  ? `${Math.round(topCandidate.score * 100)}%`
                  : null;
            const matchedHeaders = [
              ...(topCandidate?.matched_id_headers ?? []),
              ...(topCandidate?.matched_required ?? []),
            ];

            return (
              <div
                key={file.classification_id}
                data-classification-file={file.file_name}
                className="flex flex-col gap-3 rounded-lg border border-[#243554] bg-[#0A1120]/60 p-4 lg:flex-row lg:items-center lg:justify-between"
              >
                <div className="space-y-1.5 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold text-[#F1F5F9]">{file.file_name}</span>
                    <span className="font-mono text-[10px] text-[#94A3B8]">
                      {file.row_count.toLocaleString()} rows
                    </span>
                    <span
                      className={`rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${verdictClasses(file.verdict)}`}
                    >
                      {file.verdict}
                    </span>
                    {file.collision && (
                      <span className="rounded border border-[#F59E0B]/40 bg-[#F59E0B]/15 px-2 py-0.5 font-mono text-[10px] font-semibold text-[#FBBF24]">
                        COLLISION
                      </span>
                    )}
                    {scorePct && (
                      <span className="font-mono text-[10px] text-[#94A3B8]">Match {scorePct}</span>
                    )}
                    {file.assigned_raw_table ? (
                      <span className="font-mono text-[10px] text-[#14B8A6]">→ {file.assigned_raw_table}</span>
                    ) : (
                      <span className="font-mono text-[10px] text-[#FBBF24]">
                        Staged as {file.staging_table} (unassigned)
                      </span>
                    )}
                  </div>

                  {matchedHeaders.length > 0 && (
                    <p className="text-[11px] text-[#94A3B8]">
                      Evidence headers: <span className="font-mono text-[#F1F5F9]">{matchedHeaders.join(', ')}</span>
                    </p>
                  )}

                  {(file.candidates?.length ?? 0) > 1 && (
                    <div className="flex flex-wrap gap-1.5 text-[10px]">
                      {file.candidates!.slice(0, 4).map((cand) => (
                        <span
                          key={cand.raw_table}
                          className="rounded border border-[#243554] bg-[#192744] px-2 py-0.5 font-mono text-[#94A3B8]"
                        >
                          {cand.raw_table} ({Math.round(cand.score * 100)}%)
                        </span>
                      ))}
                    </div>
                  )}

                  {(file.missing_required?.length ?? 0) > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-0.5">
                      {file.missing_required!.map((missing) => (
                        <span
                          key={missing}
                          className="rounded border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-2 py-0.5 text-[10px] text-[#FBBF24]"
                        >
                          Missing required: {missing}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  {canMutate && !file.assigned_raw_table && file.suggested_raw_table && !classification.domains_confirmed && (
                    <button
                      type="button"
                      disabled={busyFileId === file.classification_id}
                      onClick={() => onReassign(file.classification_id, file.suggested_raw_table!)}
                      className="rounded border border-[#14B8A6]/40 bg-[#14B8A6]/15 px-2.5 py-1.5 text-[11px] font-semibold text-[#14B8A6] hover:bg-[#14B8A6]/25 disabled:opacity-50"
                    >
                      Accept suggestion: {file.suggested_raw_table}
                    </button>
                  )}

                  {canMutate && (
                    <select
                      aria-label={`Assign table for ${file.file_name}`}
                      value={file.assigned_raw_table ?? ''}
                      disabled={classification.domains_confirmed || busyFileId === file.classification_id}
                      onChange={(e) => {
                        if (e.target.value) onReassign(file.classification_id, e.target.value);
                      }}
                      className="rounded border border-[#243554] bg-[#192744] px-2.5 py-1.5 text-xs text-[#F1F5F9] disabled:opacity-60"
                    >
                      <option value="" disabled>
                        Unassigned — select target...
                      </option>
                      {targets.map((target) => (
                        <option key={target.raw_table} value={target.raw_table}>
                          {target.raw_table} — {target.display_name}
                        </option>
                      ))}
                      <option value="exclude">Exclude from migration</option>
                    </select>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {excluded.length > 0 && (
        <div className="rounded-lg border border-[#243554] bg-[#0A1120]/40 p-3 text-xs space-y-1.5">
          <div className="font-semibold text-[#94A3B8]">Excluded Source Files (Logged in Audit Ledger)</div>
          <ul className="space-y-1 text-[11px] text-[#94A3B8]">
            {excluded.map((item) => (
              <li key={item.classification_id} className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[#F1F5F9]">{item.file_name}</span>
                <span>({item.row_count.toLocaleString()} rows)</span>
                {item.exclude_reason && <span>· {item.exclude_reason}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
};

interface RulePlanSectionProps {
  classification: DomainClassificationResponse;
  warnings: string[];
  canMutate: boolean;
  confirming: boolean;
  unlocking: boolean;
  onConfirm: () => void;
  onUnconfirm: () => void;
  onProceed: () => void;
}

const RulePlanSection: React.FC<RulePlanSectionProps> = ({
  classification,
  warnings,
  canMutate,
  confirming,
  unlocking,
  onConfirm,
  onUnconfirm,
  onProceed,
}) => {
  const plan = classification.rule_plan;

  return (
    <section
      aria-label="Tuned rule plan"
      className="rounded-xl border border-[#243554] bg-[#111C33] p-5 shadow-lg space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#243554] pb-3">
        <div className="flex items-center gap-2">
          <Sliders className="size-4 text-[#14B8A6]" />
          <div>
            <h2 className="text-base font-bold text-[#F1F5F9]">Tuned Validation &amp; Reconciliation Plan</h2>
            <p className="text-[11px] text-[#94A3B8]">
              Only active domains are mapped, validated, reconciled, and exported.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
          <span className="rounded border border-[#14B8A6]/40 bg-[#14B8A6]/15 px-2.5 py-0.5 text-[#14B8A6]">
            {plan.total_active_rules ?? 0} domain rules active
          </span>
          <span className="rounded border border-[#243554] bg-[#192744] px-2.5 py-0.5 text-[#F1F5F9]">
            {plan.total_active_cross_domain_rules ?? 0} cross-domain rules active
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {(plan.domains ?? []).map((entry) => (
          <div
            key={entry.domain}
            className={`rounded-lg border p-3 text-xs space-y-1.5 ${
              entry.active
                ? 'border-[#14B8A6]/40 bg-[#0A1120]/70'
                : 'border-[#243554] bg-[#0A1120]/30 opacity-70'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <DomainBadge domain={entry.domain} />
              <span
                className={`font-mono text-[10px] uppercase ${
                  entry.active ? 'text-[#4ADE80]' : 'text-[#94A3B8]'
                }`}
              >
                {entry.active ? 'Active' : 'Skipped'}
              </span>
            </div>
            <div className="font-semibold text-[#F1F5F9]">{entry.display_name}</div>
            <div className="font-mono text-[10px] text-[#94A3B8]">
              {entry.active
                ? `${entry.rule_ids?.length ?? 0} rules · ${(entry.control_totals?.length ?? 0)} control totals`
                : `${entry.skipped_rule_ids?.length ?? 0} rules skipped`}
            </div>
          </div>
        ))}
      </div>

      {(plan.cross_domain_rules?.length ?? 0) > 0 && (
        <div className="flex flex-wrap gap-2 text-[11px]">
          {plan.cross_domain_rules!.map((xd) => (
            <span
              key={xd.rule_id}
              className={`rounded border px-2 py-1 font-mono ${
                xd.will_run
                  ? 'border-[#22C55E]/40 bg-[#22C55E]/10 text-[#4ADE80]'
                  : 'border-[#243554] bg-[#0A1120]/50 text-[#94A3B8]'
              }`}
              title={xd.reason}
            >
              {xd.rule_id}: {xd.will_run ? 'Will run' : `Skipped (${xd.reason})`}
            </span>
          ))}
        </div>
      )}

      {warnings.length > 0 && (
        <div
          role="status"
          className="rounded-lg border border-[#F59E0B]/40 bg-[#F59E0B]/15 p-3 text-xs text-[#FBBF24] space-y-1"
        >
          <div className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="size-4 shrink-0" />
            <span>Domain Plan Warnings</span>
          </div>
          <ul className="list-disc pl-5 space-y-0.5 text-[11px]">
            {warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-col gap-3 border-t border-[#243554] pt-4 sm:flex-row sm:items-center sm:justify-between">
        {classification.domains_confirmed ? (
          <>
            <div className="flex items-center gap-2 text-xs text-[#4ADE80]">
              <CheckCircle2 className="size-4 shrink-0" />
              <span>
                Domains confirmed ({(classification.active_domains ?? []).join(', ')}) by{' '}
                <strong className="font-mono">{classification.domains_confirmed_by}</strong>
                {classification.domains_confirmed_at ? ` at ${classification.domains_confirmed_at}` : ''}.
              </span>
            </div>
            {canMutate && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={unlocking}
                  onClick={onUnconfirm}
                  className="inline-flex items-center gap-1.5 rounded border border-[#243554] bg-[#192744] px-3 py-2 text-xs font-semibold text-[#F1F5F9] hover:border-[#F59E0B] disabled:opacity-50"
                >
                  {unlocking ? <Loader2 className="size-3.5 animate-spin" /> : <LockOpen className="size-3.5" />}
                  <span>Unlock &amp; Edit Domains</span>
                </button>
                <button
                  type="button"
                  onClick={onProceed}
                  className="inline-flex items-center gap-1.5 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120] hover:bg-[#0D9488]"
                >
                  <span>Proceed to Step 3: Profile &amp; Mask</span>
                  <ArrowRight className="size-3.5" />
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="text-xs text-[#94A3B8]">
              {!classification.can_confirm ? (
                <span className="text-[#FBBF24]">
                  Assign or exclude {classification.unassigned_count} unassigned file
                  {classification.unassigned_count === 1 ? '' : 's'} before confirming domains.
                </span>
              ) : (
                <span>Ready to lock in active domains and unlock Step 3 (Profile &amp; Mask).</span>
              )}
            </div>
            {canMutate && (
              <button
                type="button"
                disabled={!classification.can_confirm || confirming}
                onClick={onConfirm}
                className="inline-flex items-center gap-1.5 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120] hover:bg-[#0D9488] disabled:cursor-not-allowed disabled:opacity-45"
              >
                {confirming ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle2 className="size-3.5" />}
                <span>{confirming ? 'Confirming...' : 'Confirm Domains & Unlock Pipeline'}</span>
              </button>
            )}
          </>
        )}
      </div>
    </section>
  );
};

interface DomainPackCardProps {
  pack: DomainStatusCard;
  signing: boolean;
  onSignoff: () => void;
}

const DomainPackCard: React.FC<DomainPackCardProps> = ({ pack, signing, onSignoff }) => {
  const isZeroUnexplained = pack.unexplained_dollars === '0.00';

  return (
    <article
      data-domain-card={pack.name}
      className="flex flex-col justify-between rounded-xl border border-[#243554] bg-[#111C33] p-5 shadow-lg"
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-[#F1F5F9]">{pack.display_name}</h2>
              <DomainBadge domain={pack.name} />
              <span className="rounded border border-[#243554] bg-[#192744] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#94A3B8]">
                {pack.depth}
              </span>
            </div>
            {pack.depends_on.length > 0 && (
              <p className="mt-1 text-[11px] text-[#94A3B8]">
                Depends on: {pack.depends_on.join(', ')}
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            {!pack.active ? (
              <span className="rounded border border-[#243554] bg-[#192744] px-2 py-0.5 text-[10px] font-semibold uppercase text-[#94A3B8]">
                Inactive
              </span>
            ) : pack.signed ? (
              <span className="inline-flex items-center gap-1 rounded border border-[#22C55E]/40 bg-[#22C55E]/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-[#4ADE80]">
                <CheckCircle2 className="size-3" />
                Signed
              </span>
            ) : (
              <span className="rounded border border-[#F59E0B]/40 bg-[#F59E0B]/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-[#FBBF24]">
                Unsigned
              </span>
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-[#243554] bg-[#0A1120]/60 p-3">
            <span className="block text-[10px] uppercase text-[#94A3B8]">Rows Loaded</span>
            <span className="mt-1 block font-mono text-lg font-bold text-[#F1F5F9]">
              {pack.rows_loaded.toLocaleString()}
            </span>
            <span className="block text-[10px] text-[#94A3B8]">
              {pack.record_counts.total_source_rows} src · {pack.record_counts.total_target_rows} canonical
            </span>
          </div>

          <div className="rounded-lg border border-[#243554] bg-[#0A1120]/60 p-3">
            <span className="block text-[10px] uppercase text-[#94A3B8]">Tier 1 Clean</span>
            <span className="mt-1 block font-mono text-lg font-bold text-[#4ADE80]">
              {pack.findings_by_tier.tier1}
            </span>
          </div>

          <div className="rounded-lg border border-[#243554] bg-[#0A1120]/60 p-3">
            <span className="block text-[10px] uppercase text-[#94A3B8]">Tier 2 Warn</span>
            <span className="mt-1 block font-mono text-lg font-bold text-[#FBBF24]">
              {pack.findings_by_tier.tier2}
            </span>
          </div>

          <div className="rounded-lg border border-[#243554] bg-[#0A1120]/60 p-3">
            <span className="block text-[10px] uppercase text-[#94A3B8]">Tier 3 Block</span>
            <span className="mt-1 block font-mono text-lg font-bold text-[#F87171]">
              {pack.findings_by_tier.tier3}
            </span>
            {pack.pending_tier3 > 0 && (
              <span className="block text-[10px] text-[#F87171]">{pack.pending_tier3} pending</span>
            )}
          </div>
        </div>

        <div
          data-unexplained-status={isZeroUnexplained ? 'clean' : 'variance'}
          className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs ${
            !pack.active
              ? 'border-[#243554] bg-[#0A1120]/40 text-[#94A3B8]'
              : isZeroUnexplained
                ? 'border-[#22C55E]/40 bg-[#22C55E]/10 text-[#4ADE80]'
                : 'border-[#EF4444]/40 bg-[#EF4444]/10 text-[#F87171]'
          }`}
        >
          <span className="flex items-center gap-1.5 font-semibold">
            {isZeroUnexplained ? <CheckCircle2 className="size-4" /> : <AlertTriangle className="size-4" />}
            Unexplained Dollars
          </span>
          <span className="font-mono font-bold">{formatDollars(pack.unexplained_dollars)}</span>
        </div>

        {pack.control_totals.length > 0 && (
          <div className="overflow-x-auto rounded-lg border border-[#243554]">
            <table className="w-full text-left text-[11px]">
              <thead className="bg-[#192744] text-[#94A3B8]">
                <tr>
                  <th scope="col" className="px-3 py-1.5">Protected field</th>
                  <th scope="col" className="px-3 py-1.5 text-right">Legacy</th>
                  <th scope="col" className="px-3 py-1.5 text-right">Verified</th>
                  <th scope="col" className="px-3 py-1.5 text-right">Variance</th>
                </tr>
              </thead>
              <tbody>
                {pack.control_totals.map((ct) => (
                  <tr key={ct.field} className="border-t border-[#243554]">
                    <td className="px-3 py-1.5 font-mono text-[#F1F5F9]">{ct.field}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#94A3B8]">{formatDollars(ct.legacy_total)}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-[#F1F5F9]">{formatDollars(ct.verified_total)}</td>
                    <td className={`px-3 py-1.5 text-right font-mono ${ct.unexplained_absolute === '0.00' ? 'text-[#4ADE80]' : 'text-[#F87171]'}`}>
                      {formatDollars(ct.unexplained_dollars)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <footer className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#243554] pt-3">
        <div className="flex items-center gap-3 text-[11px]">
          <Link to={`/validation?domain=${pack.name}`} className="text-[#14B8A6] hover:underline">
            Findings
          </Link>
          <Link to={`/review-queue?domain=${pack.name}`} className="text-[#14B8A6] hover:underline">
            Review Queue
          </Link>
        </div>

        {pack.signed && pack.signoff ? (
          <div className="text-right text-[11px] text-[#4ADE80]">
            <div className="flex items-center justify-end gap-1 font-semibold">
              <ShieldCheck className="size-3.5" />
              <span>
                Signed by {pack.signoff.signed_by_user} ({pack.signoff.signed_by_role})
              </span>
            </div>
            <div className="font-mono text-[10px] text-[#94A3B8]">
              {pack.signoff.domain_manifest_sha256.slice(0, 12)} · {pack.signoff.signed_at_utc}
            </div>
          </div>
        ) : pack.can_user_sign ? (
          <button
            type="button"
            disabled={!pack.can_sign || signing}
            onClick={onSignoff}
            className="inline-flex items-center gap-1.5 rounded bg-[#14B8A6] px-3 py-1.5 text-xs font-semibold text-[#0A1120] hover:bg-[#0D9488] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {signing ? <Loader2 className="size-3.5 animate-spin" /> : <ShieldCheck className="size-3.5" />}
            <span>{signing ? 'Signing...' : `Sign off ${pack.display_name}`}</span>
          </button>
        ) : (
          <span className="text-[11px] text-[#94A3B8]">
            {pack.has_money_fields
              ? 'Contains protected money fields — requires controller or admin sign-off.'
              : `Requires ${pack.signoff_roles.join(', ')} to sign off`}
          </span>
        )}
      </footer>
    </article>
  );
};
