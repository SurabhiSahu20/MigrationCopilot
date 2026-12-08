import { formatDollars } from '../components/ControlTotalsTable';
import React, { useState, useEffect } from 'react';
import { useMigration } from '../components/Layout';
import { useNavigate } from 'react-router-dom';
import { dedupApi } from '../api/client';
import { DedupCluster, DedupResponse, DuplicatePairAdvice } from '../api/types';
import { TierBadge } from '../components/TierBadge';
import { PairAdvice } from '../components/PairAdvice';
import {
  ArrowRight,
  GitMerge,
  Loader2
} from 'lucide-react';

export const DedupPage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [dedupResult, setDedupResult] = useState<DedupResponse | null>(null);
  const [clusters, setClusters] = useState<DedupCluster[]>([]);
  const [advice, setAdvice] = useState<DuplicatePairAdvice[]>([]);
  const [tierFilter, setTierFilter] = useState<'all' | 'tier2' | 'tier3'>('all');
  const [error, setError] = useState<string | null>(null);

  const { migrationId, refreshStatus, liveAIProvider } = useMigration();
  const activeMigrationId = migrationId ?? '';

  const loadClusters = async () => {
    setLoading(true);
    try {
      const res = await dedupApi.getClusters(activeMigrationId);
      setClusters(res.clusters || []);
      setAdvice(res.advice ?? []);
    } catch {
      // Not executed yet
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadClusters();
  }, []);

  const handleRunDedup = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await dedupApi.runDedup(activeMigrationId);
      setDedupResult(res);
      void refreshStatus();
      const details = await dedupApi.getClusters(activeMigrationId);
      setClusters(details.clusters);
      setAdvice(details.advice ?? []);
    } catch (err: any) {
      setError(err.message || 'Deduplication failed');
    } finally {
      setRunning(false);
    }
  };

  const filteredClusters = clusters.filter((c) => {
    if (tierFilter === 'tier2' && c.tier !== 2) return false;
    if (tierFilter === 'tier3' && c.tier !== 3) return false;
    return true;
  });

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] space-y-3">
        <Loader2 className="w-8 h-8 text-[#14B8A6] animate-spin" />
        <p className="text-xs text-[#94A3B8]">Loading customer duplicate clusters...</p>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2 text-xs text-[#14B8A6] font-semibold uppercase tracking-wider mb-1">
            <span>Step 6 of 8</span>
            <span>·</span>
            <span>Cross-Department Customer Deduplication</span>
          </div>
          <h1 className="text-2xl font-bold text-[#F1F5F9]">Cross-Department Customer Entity Resolution</h1>
          <p className="text-xs text-[#94A3B8] mt-1">
            Blocked rapidfuzz matching unifies duplicate customer records across Sales, Service, and Accounting into canonical CUST-U-XXXXX profiles with full merge lineage.
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <button
            onClick={handleRunDedup}
            disabled={running}
            className="flex items-center space-x-1.5 px-4 py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition disabled:opacity-50"
          >
            {running ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <GitMerge className="w-3.5 h-3.5" />}
            <span>{running ? 'Matching with rapidfuzz...' : 'Run Deduplication'}</span>
          </button>

          {(clusters.length > 0 || dedupResult !== null) && (
            <button
              onClick={() => navigate('/review-queue')}
              className="flex items-center space-x-1.5 px-4 py-2 bg-[#192744] hover:bg-[#243554] border border-[#14B8A6]/40 text-[#14B8A6] font-semibold text-xs rounded transition"
            >
              <span>Proceed to Step 7: Review Queue</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      <section className="space-y-3 rounded-lg border border-[#14B8A6]/40 bg-[#111C33] p-4">
        <h2 className="text-sm font-semibold text-[#F1F5F9]">AI duplicate advice</h2>
        {advice.length === 0 && <p className="text-xs text-[#94A3B8]">
          {dedupResult || clusters.length > 0 ? 'No ambiguous pairs to review.' :
            liveAIProvider ? `Run deduplication to review ambiguous pairs with ${liveAIProvider} where available.` :
              'Run deduplication to surface the evidence for ambiguous pairs.'}
        </p>}
        {advice.length > 0 && <h3 className="text-xs font-semibold text-[#5EEAD4]">Ambiguous customer pairs · {advice.filter(pair => pair.source === 'live').length} live AI recommendations</h3>}
        <p className="text-xs text-[#94A3B8]">Review proposed clusters in the Review Queue. The recommendation leaves the merge decision with the reviewer.</p>
        {advice.map(pair => <PairAdvice key={`${pair.first_id}:${pair.second_id}`} pair={pair} />)}
      </section>

      {error && (
        <div className="p-3 bg-[#EF4444]/15 border border-[#EF4444]/40 rounded text-xs text-[#F87171]">
          {error}
        </div>
      )}

      {/* KPI Metric Summary */}
      {dedupResult && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Total Source Rows</span>
            <div className="mt-2 text-2xl font-bold font-mono text-[#F1F5F9]">
              {dedupResult.total_source_records}
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Sales (60) + Service (60) + Accounting (30)</p>
          </div>

          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Unified Profiles Created</span>
            <div className="mt-2 text-2xl font-bold font-mono text-[#14B8A6]">
              {dedupResult.total_unified_customers}
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">45 cross-dept duplicates consolidated</p>
          </div>

          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Tier 2 · Clean Merges</span>
            <div className="mt-2 text-2xl font-bold font-mono text-[#FBBF24]">
              {dedupResult.tier2_clusters}
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Score ≥ 90.0 with $0 deposit/balance</p>
          </div>

          <div className="bg-[#111C33] border border-[#243554] p-4 rounded-xl shadow-lg">
            <span className="text-[11px] font-semibold text-[#94A3B8] uppercase block">Tier 3 · Money Gate Merges</span>
            <div className="mt-2 text-2xl font-bold font-mono text-[#F87171]">
              {dedupResult.tier3_clusters}
            </div>
            <p className="text-[10px] text-[#94A3B8] mt-1">Deposit or balance forced to human review</p>
          </div>
        </div>
      )}

      {/* Filter Tabs */}
      {clusters.length > 0 && (
        <div className="flex space-x-2 border-b border-[#243554] pb-2">
          <button
            onClick={() => setTierFilter('all')}
            className={`px-3 py-1.5 rounded text-xs font-semibold transition ${
              tierFilter === 'all'
                ? 'bg-[#192744] text-[#14B8A6] border border-[#14B8A6]/40'
                : 'text-[#94A3B8] hover:text-[#F1F5F9]'
            }`}
          >
            All Duplicate Clusters ({clusters.length})
          </button>
          <button
            onClick={() => setTierFilter('tier2')}
            className={`px-3 py-1.5 rounded text-xs font-semibold transition ${
              tierFilter === 'tier2'
                ? 'bg-[#192744] text-[#FBBF24] border border-[#F59E0B]/40'
                : 'text-[#94A3B8] hover:text-[#F1F5F9]'
            }`}
          >
            Tier 2 One-Click Merges ({clusters.filter((c) => c.tier === 2).length})
          </button>
          <button
            onClick={() => setTierFilter('tier3')}
            className={`px-3 py-1.5 rounded text-xs font-semibold transition ${
              tierFilter === 'tier3'
                ? 'bg-[#192744] text-[#F87171] border border-[#EF4444]/40'
                : 'text-[#94A3B8] hover:text-[#F1F5F9]'
            }`}
          >
            Tier 3 Money Gate Merges ({clusters.filter((c) => c.tier === 3).length})
          </button>
        </div>
      )}

      {/* Cluster Cards */}
      <div className="space-y-4">
        {filteredClusters.map((cluster) => (
          <div
            key={cluster.unified_id}
            className="bg-[#111C33] border border-[#243554] rounded-xl overflow-hidden shadow-lg"
          >
            {/* Card Header */}
            <div className="p-4 bg-[#192744] border-b border-[#243554] flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center space-x-3">
                <span className="font-mono text-xs font-bold text-[#14B8A6] bg-[#0A1120] px-2.5 py-1 rounded border border-[#243554]">
                  {cluster.unified_id}
                </span>
                <span className="font-bold text-sm text-[#F1F5F9]">{cluster.name}</span>
                <span className="text-[11px] font-mono text-[#94A3B8]">{cluster.sources.length} Linked Records</span>
              </div>

              <div className="flex items-center space-x-3">
                <div className="text-xs font-mono">
                  <span className="text-[#94A3B8]">Match Score: </span>
                  <span className="text-[#14B8A6] font-bold">{cluster.score}%</span>
                </div>
                <TierBadge tier={cluster.tier as 1 | 2 | 3} touchesMoney={cluster.touches_money} />
              </div>
            </div>

            {/* Unified Profile Summary */}
            <div className="p-4 grid grid-cols-1 md:grid-cols-4 gap-4 border-b border-[#243554]/60 text-xs">
              <div>
                <span className="text-[10px] text-[#94A3B8] uppercase block">Primary Email</span>
                <span className="font-mono text-[#F1F5F9]">{cluster.email || 'None'}</span>
              </div>
              <div>
                <span className="text-[10px] text-[#94A3B8] uppercase block">Primary Phone</span>
                <span className="font-mono text-[#F1F5F9]">{cluster.phone || 'None'}</span>
              </div>
              <div>
                <span className="text-[10px] text-[#94A3B8] uppercase block">Verified Address</span>
                <span className="text-[#F1F5F9] truncate block">{cluster.address || 'None'}</span>
              </div>
              <div className="flex space-x-3">
                <div>
                  <span className="text-[10px] text-[#94A3B8] uppercase block">Total Deposit</span>
                  <span className={`font-mono font-bold ${cluster.customer_deposit !== '0.00' ? 'text-[#FBBF24]' : 'text-[#94A3B8]'}`}>
                    {cluster.customer_deposit === null ? "Unparseable" : formatDollars(cluster.customer_deposit)}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-[#94A3B8] uppercase block">AR Balance</span>
                  <span className={`font-mono font-bold ${cluster.balance_due !== '0.00' ? 'text-[#F87171]' : 'text-[#94A3B8]'}`}>
                    {cluster.balance_due === null ? "Unparseable" : formatDollars(cluster.balance_due)}
                  </span>
                </div>
              </div>
            </div>

            {/* Department Sources Breakdown */}
            <div className="p-4 bg-[#0A1120]/40">
              <span className="text-[10px] text-[#94A3B8] uppercase font-semibold block mb-2">
                Originating Department Records (Merge Lineage)
              </span>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
                {cluster.sources.map((src, idx) => (
                  <div key={idx} className="p-2.5 rounded bg-[#192744]/60 border border-[#243554] text-xs">
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-mono text-[11px] font-bold text-[#14B8A6]">{src.legacy_id}</span>
                      <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-[#0A1120] text-[#94A3B8]">
                        {src.source_table.replace('raw_customers_', '').toUpperCase()}
                      </span>
                    </div>
                    <div className="text-[11px] text-[#94A3B8]">
                      Status: <span className="font-mono text-[#4ADE80]">{src.status}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ))}
        {dedupResult && clusters.length === 0 && (
          <div className="rounded-xl border border-[#243554] bg-[#111C33] p-5 text-xs text-[#94A3B8]">
            No customer tables are active in the confirmed domain set. Proceed directly to Step 7 (Review Queue).
          </div>
        )}
      </div>
    </div>
  );
};
