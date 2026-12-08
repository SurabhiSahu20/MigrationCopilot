import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  GitCompareArrows,
  Layers,
  Loader2,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { domainsApi } from '../api/client';
import { DomainStatusCard, DomainsOverviewResponse } from '../api/types';
import { formatDollars } from '../components/ControlTotalsTable';
import { DomainBadge } from '../components/DomainBadge';
import { useMigration } from '../components/Layout';
import { useAuth } from '../context/AuthContext';

export const DomainsPage: React.FC = () => {
  const { user } = useAuth();
  const { migrationId, refreshStatus } = useMigration();
  const [overview, setOverview] = useState<DomainsOverviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [signingDomain, setSigningDomain] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDomains = useCallback(async () => {
    if (!migrationId) return;
    setLoading(true);
    setError(null);
    try {
      const next = await domainsApi.list(migrationId);
      setOverview(next);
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

  if (!migrationId) {
    return (
      <div className="mx-auto max-w-4xl space-y-4">
        <h1 className="text-2xl font-bold text-[#F1F5F9]">Domains Overview</h1>
        <p className="text-sm text-[#94A3B8]">
          Upload legacy exports or load the synthetic bundle to inspect department domain packs.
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

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#14B8A6]">
            <Layers className="size-3.5" />
            <span>Department Domain Packs</span>
          </div>
          <h1 className="text-2xl font-bold text-[#F1F5F9]">Domains Overview &amp; Sign-Offs</h1>
          <p className="mt-1 text-xs text-[#94A3B8]">
            Track row counts, findings by tier, protected control totals, and department sign-offs across every active pack.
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
          {user?.role !== 'viewer' && (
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
          <p className="text-xs text-[#94A3B8]">Loading domain packs...</p>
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
