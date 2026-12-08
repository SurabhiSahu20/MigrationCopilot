import { formatDollars } from '../components/ControlTotalsTable';
import React, { useState, useEffect } from 'react';
import { useMigration } from '../components/Layout';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { mappingApi, validationApi } from '../api/client';
import { ValidationFinding, ValidationSummary } from '../api/types';
import { DomainBadge, DOMAIN_FILTER_OPTIONS } from '../components/DomainBadge';
import { TierBadge } from '../components/TierBadge';
import {
  ArrowRight,
  RefreshCw,
  Filter,
  Loader2,
  Search
} from 'lucide-react';

export const ValidationPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const domainFilter = searchParams.get('domain') || 'all';
  const [loading, setLoading] = useState(true);
  const [mappingsConfirmed, setMappingsConfirmed] = useState(false);
  const [running, setRunning] = useState(false);
  const [summary, setSummary] = useState<ValidationSummary | null>(null);
  const [findings, setFindings] = useState<ValidationFinding[]>([]);
  const [tierFilter, setTierFilter] = useState<'all' | 'tier3' | 'tier2' | 'money'>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [error, setError] = useState<string | null>(null);

  const { migrationId, refreshStatus } = useMigration();
  const activeMigrationId = migrationId ?? '';

  useEffect(() => {
    if (!activeMigrationId) return;
    let current = true;
    setLoading(true);
    setSummary(null);
    setFindings([]);
    setError(null);
    setMappingsConfirmed(false);

    async function loadFindings() {
      try {
        const mapping = await mappingApi.getMappings(activeMigrationId);
        if (!current) return;
        const confirmed = mapping.proposals.some(proposal => proposal.status === 'confirmed')
          || mapping.quarantined.some(column => column.resolution_status === 'MAPPED_MANUALLY');
        setMappingsConfirmed(confirmed);
        if (!confirmed) return;
        const result = await validationApi.getFindings(activeMigrationId);
        if (current) {
          setFindings(result.findings);
          setSummary(result.summary);
        }
      } catch (reason) {
        if (current && (reason as { status?: number }).status !== 409) {
          setError(reason instanceof Error ? reason.message : 'Could not load validation results.');
        }
      } finally {
        if (current) setLoading(false);
      }
    }
    void loadFindings();
    return () => { current = false; };
  }, [activeMigrationId]);

  const handleRunValidation = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await validationApi.runValidation(activeMigrationId);
      setSummary(res.summary);
      setFindings(res.findings);
      void refreshStatus();
    } catch (err: any) {
      setError(err.message || 'Validation scan failed');
    } finally {
      setRunning(false);
    }
  };

  const setDomainFilter = (domain: string) => {
    const next = new URLSearchParams(searchParams);
    if (domain === 'all') next.delete('domain');
    else next.set('domain', domain);
    setSearchParams(next, { replace: true });
  };

  const matchesDomain = (f: ValidationFinding, filter: string) => {
    if (filter === 'all') return true;
    const dom = f.domain ?? 'core';
    if (filter === 'cross_domain') return dom === 'cross_domain';
    return dom === filter || (f.related_domains ?? []).includes(filter);
  };

  const domainScopedFindings = findings.filter((f) => matchesDomain(f, domainFilter));

  const filteredFindings = domainScopedFindings.filter((f) => {
    if (tierFilter === 'tier3' && f.tier !== 3) return false;
    if (tierFilter === 'tier2' && f.tier !== 2) return false;
    if (tierFilter === 'money' && !f.touches_money) return false;
    if (searchQuery) {
      const q = searchQuery.toLowerCase();
      return (
        f.rule_id.toLowerCase().includes(q) ||
        f.record_ref.toLowerCase().includes(q) ||
        f.message.toLowerCase().includes(q) ||
        f.entity_table.toLowerCase().includes(q)
      );
    }
    return true;
  });

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] space-y-3">
        <Loader2 className="w-8 h-8 text-[#14B8A6] animate-spin" />
        <p className="text-xs text-[#94A3B8]">Loading validation findings...</p>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2 text-xs text-[#14B8A6] font-semibold uppercase tracking-wider mb-1">
            <span>Step 5 of 8</span>
            <span>·</span>
            <span>Deterministic Validation Engine</span>
          </div>
          <h1 className="text-2xl font-bold text-[#F1F5F9]">100% Row Integrity & Accounting Rules</h1>
          <p className="text-xs text-[#94A3B8] mt-1">
            Deterministic Python & DuckDB validators check ISO 3779 VINs, odometer monotonicity, RO line sums, and GL balances with exact decimal precision.
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <button
            onClick={handleRunValidation}
            disabled={running || !mappingsConfirmed}
            className="flex items-center space-x-1.5 px-4 py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition disabled:opacity-50"
          >
            {running ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>{running ? 'Scanning Rows...' : 'Run Rule Engine'}</span>
          </button>

          {summary && (
            <button
              onClick={() => navigate('/dedup')}
              className="flex items-center space-x-1.5 px-4 py-2 bg-[#192744] hover:bg-[#243554] border border-[#14B8A6]/40 text-[#14B8A6] font-semibold text-xs rounded transition"
            >
              <span>Proceed to Step 6: Deduplication</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 bg-[#EF4444]/15 border border-[#EF4444]/40 rounded text-xs text-[#F87171]">
          {error}
        </div>
      )}

      {!error && !summary && (
        <p role="status" className="rounded border border-[#243554] bg-[#111C33] p-4 text-sm text-[#94A3B8]">
          {mappingsConfirmed ? 'Run the Rule Engine to see the tier counts.' : (
            <>Confirm your column mappings in <Link to="/mapping" className="text-[#14B8A6] underline">AI Mapping</Link> before running validation.</>
          )}
        </p>
      )}

      {/* Metric KPI Cards */}
      {summary && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Tier 1 · Clean Records</span>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-2xl font-bold font-mono text-[#4ADE80]">{summary.tier1_clean_records}</span>
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Passed all rules with no manual review needed.</p>
          </div>

          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Tier 2 · Non-Financial</span>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-2xl font-bold font-mono text-[#FBBF24]">{summary.tier2_warning_count}</span>
              <span className="text-[10px] text-[#FBBF24] bg-[#F59E0B]/15 px-2 py-0.5 rounded border border-[#F59E0B]/30">
                One-Click
              </span>
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Normalizable dates & closed RO warnings.</p>
          </div>

          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Tier 3 · Blocked Exceptions</span>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-2xl font-bold font-mono text-[#F87171]">{summary.tier3_critical_count}</span>
              <span className="text-[10px] text-[#F87171] bg-[#EF4444]/15 px-2 py-0.5 rounded border border-[#EF4444]/30">
                Hard Block
              </span>
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Bad VINs, rollbacks, and orphaned open ROs.</p>
          </div>

          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Unexplained Dollars</span>
            <div className="flex items-baseline justify-between mt-2">
              <span className={`text-2xl font-bold font-mono ${summary.unexplained_dollars !== '0.00' ? 'text-[#F87171]' : 'text-[#4ADE80]'}`}>
                {formatDollars(summary.unexplained_dollars)}
              </span>
              <span className={`text-[10px] px-2 py-0.5 rounded border ${
                summary.unexplained_dollars !== '0.00'
                  ? 'bg-[#EF4444]/15 border-[#EF4444]/40 text-[#F87171]'
                  : 'bg-[#22C55E]/15 border-[#22C55E]/40 text-[#4ADE80]'
              }`}>
                {summary.unexplained_dollars !== '0.00' ? 'Flagged variance' : 'No flagged variance'}
              </span>
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Exact sum of broken RO totals and unbalanced GLs.</p>
          </div>
        </div>
      )}

      {/* Filter Bar & Search */}
      {findings.length > 0 && (
        <div className="bg-[#111C33] border border-[#243554] p-3 rounded-xl space-y-3 shadow-md">
          <div className="flex flex-wrap items-center gap-2">
            {DOMAIN_FILTER_OPTIONS.map((opt) => {
              const count = findings.filter((f) => matchesDomain(f, opt.key)).length;
              return (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setDomainFilter(opt.key)}
                  className={`rounded border px-2.5 py-1 text-xs font-semibold transition ${
                    domainFilter === opt.key
                      ? 'border-[#14B8A6] bg-[#14B8A6]/15 text-[#14B8A6]'
                      : 'border-[#243554] bg-[#192744] text-[#94A3B8] hover:text-[#F1F5F9]'
                  }`}
                >
                  {opt.label} ({count})
                </button>
              );
            })}
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center space-x-2 overflow-x-auto pb-1 sm:pb-0">
              <Filter className="w-3.5 h-3.5 text-[#94A3B8] flex-shrink-0" />
              <button
                onClick={() => setTierFilter('all')}
                className={`px-2.5 py-1 rounded text-xs font-semibold transition ${
                  tierFilter === 'all'
                    ? 'bg-[#14B8A6] text-[#0A1120]'
                    : 'bg-[#192744] text-[#94A3B8] hover:text-[#F1F5F9]'
                }`}
              >
                All Findings ({domainScopedFindings.length})
              </button>
              <button
                onClick={() => setTierFilter('tier3')}
                className={`px-2.5 py-1 rounded text-xs font-semibold transition ${
                  tierFilter === 'tier3'
                    ? 'bg-[#EF4444] text-[#F1F5F9]'
                    : 'bg-[#192744] text-[#F87171] hover:bg-[#192744]/80'
                }`}
              >
                Tier 3 Blockers ({domainScopedFindings.filter((f) => f.tier === 3).length})
              </button>
              <button
                onClick={() => setTierFilter('tier2')}
                className={`px-2.5 py-1 rounded text-xs font-semibold transition ${
                  tierFilter === 'tier2'
                    ? 'bg-[#F59E0B] text-[#0A1120]'
                    : 'bg-[#192744] text-[#FBBF24] hover:bg-[#192744]/80'
                }`}
              >
                Tier 2 Warnings ({domainScopedFindings.filter((f) => f.tier === 2).length})
              </button>
              <button
                onClick={() => setTierFilter('money')}
                className={`px-2.5 py-1 rounded text-xs font-semibold transition ${
                  tierFilter === 'money'
                    ? 'bg-[#F59E0B] text-[#0A1120]'
                    : 'bg-[#192744] text-[#FBBF24] hover:bg-[#192744]/80'
                }`}
              >
                Touches Money ({domainScopedFindings.filter((f) => f.touches_money).length})
              </button>
            </div>

            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute left-3 top-2.5 text-[#94A3B8]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search rule ID, VIN, or record..."
                className="pl-8 pr-3 py-1.5 bg-[#0A1120] border border-[#243554] rounded text-xs text-[#F1F5F9] placeholder-[#94A3B8] focus:border-[#14B8A6] focus:outline-none w-full sm:w-64"
              />
            </div>
          </div>
        </div>
      )}

      {/* Findings Table */}
      {findings.length > 0 && (
        <div className="bg-[#111C33] border border-[#243554] rounded-xl overflow-hidden shadow-lg">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-[#243554] text-left text-xs">
              <thead className="bg-[#192744] text-[#94A3B8] uppercase text-[10px] font-semibold tracking-wider">
                <tr>
                  <th scope="col" className="px-4 py-3">Rule ID & Tier</th>
                  <th scope="col" className="px-4 py-3">Entity & Record Ref</th>
                  <th scope="col" className="px-4 py-3">Legacy Value</th>
                  <th scope="col" className="px-4 py-3">Expected / Normalized</th>
                  <th scope="col" className="px-4 py-3 text-right">Delta ($)</th>
                  <th scope="col" className="px-4 py-3">Audit Finding Message</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#243554]/50">
                {filteredFindings.map((f) => (
                  <tr key={f.finding_id} className="hover:bg-[#192744]/40 transition">
                    <td className="px-4 py-3">
                      <div className="font-mono font-bold text-xs text-[#F1F5F9] mb-1">{f.rule_id}</div>
                      <div className="flex flex-wrap items-center gap-1">
                        <TierBadge tier={f.tier as 1 | 2 | 3} touchesMoney={f.touches_money} />
                        <DomainBadge domain={f.domain ?? 'core'} relatedDomains={f.related_domains} />
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px]">
                      <span className="text-[#94A3B8] block">{f.entity_table}</span>
                      <span className="text-[#14B8A6] font-semibold">{f.record_ref}</span>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-[#F87171] max-w-xs truncate">
                      {f.legacy_value}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-[#4ADE80] max-w-xs truncate">
                      {f.expected_value}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-bold">
                      {f.delta_amount !== '0.00' ? (
                        <span className="text-[#F87171]">{formatDollars(f.delta_amount)}</span>
                      ) : (
                        <span className="text-[#94A3B8]">$0.00</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[#F1F5F9] text-xs max-w-md">
                      {f.message}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
