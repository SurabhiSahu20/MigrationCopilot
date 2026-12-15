import type { MappingTransformPreview, ResolveQuarantineRequest } from '../api/types';
import React, { useState, useEffect } from 'react';
import { useMigration } from '../components/Layout';
import { useNavigate } from 'react-router-dom';
import { mappingApi } from '../api/client';
import { MappingProposal, MappingResponse, QuarantinedColumn } from '../api/types';
import { ConfidenceBadge } from '../components/ConfidenceBadge';
import { DomainBadge, DOMAIN_FILTER_OPTIONS, inferTableDomain } from '../components/DomainBadge';
import { QuarantineDrawer } from '../components/QuarantineDrawer';
import {
  Cpu,
  ArrowRight,
  CheckCircle2,
  ShieldAlert,
  Loader2,
  Check,
  Sparkles
} from 'lucide-react';

function TransformResult({ preview }: { preview: MappingTransformPreview | string }) {
  return <div role="status" className="mt-1 whitespace-normal text-[#94A3B8]">
    {typeof preview === 'string'
      ? preview === 'loading' ? 'Checking sample…' : preview
      : <>{preview.sampled} sampled → {preview.targets.join(', ')}<br />
        {preview.changed} changed · {preview.failed} failed</>}
  </div>;
}

export const MappingPage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [runningAgent, setRunningAgent] = useState(false);
  const [proposals, setProposals] = useState<MappingProposal[]>([]);
  const [quarantined, setQuarantined] = useState<QuarantinedColumn[]>([]);
  const [activeTab, setActiveTab] = useState<'mapped' | 'quarantine'>('mapped');
  const [domainFilter, setDomainFilter] = useState<string>('all');
  const [mappingMode, setMappingMode] = useState<MappingResponse["mapping_mode"]>(null);
  const [error, setError] = useState<string | null>(null);
  const [previews, setPreviews] = useState<Record<string, MappingTransformPreview | 'loading' | string>>({});
  const previewMapping = async (id: string) => {
    setPreviews(previous => ({ ...previous, [id]: 'loading' }));
    try {
      const result = await mappingApi.preview(activeMigrationId, id);
      setPreviews(previous => ({ ...previous, [id]: result }));
    } catch (err) {
      setPreviews(previous => ({ ...previous, [id]: err instanceof Error ? err.message : 'Preview unavailable' }));
    }
  };
  
  // Quarantine Drawer State
  const [selectedQuarantineCol, setSelectedQuarantineCol] = useState<QuarantinedColumn | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const { migrationId, refreshStatus, liveAIProvider } = useMigration();
  const activeMigrationId = migrationId ?? '';

  const loadCurrentMappings = async () => {
    setLoading(true);
    try {
      const res = await mappingApi.getMappings(activeMigrationId);
      setProposals(res.proposals || []);
      setQuarantined(res.quarantined || []);
      setMappingMode(res.mapping_mode);
    } catch {
      // Not run yet
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadCurrentMappings();
  }, []);

  const handleRunAgent = async () => {
    setRunningAgent(true);
    setError(null);
    try {
      const res = await mappingApi.runMapping(activeMigrationId);
      setProposals(res.proposals || []);
      setQuarantined(res.quarantined || []);
      setMappingMode(res.mapping_mode);
      void refreshStatus();
    } catch (err: any) {
      setError(err.message || 'AI Mapping failed');
    } finally {
      setRunningAgent(false);
    }
  };

  const handleConfirmSingle = async (proposalId: string) => {
    setError(null);
    try {
      await mappingApi.confirmProposal(activeMigrationId, proposalId);
      await loadCurrentMappings();
      void refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Confirmation failed.');
    }
  };

  const handleConfirmAll = async () => {
    setError(null);
    try {
      await mappingApi.confirmAllHighConfidence(activeMigrationId);
      await loadCurrentMappings();
      void refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Confirmation failed.');
    }
  };

  const handleResolveQuarantine = async (
    quarantineId: string,
    action: ResolveQuarantineRequest['action'],
    targetTable?: string,
    targetColumn?: string,
    customColumn?: string
  ) => {
    await mappingApi.resolveQuarantine(activeMigrationId, quarantineId, action, targetTable, targetColumn, customColumn);
    void refreshStatus();
    setQuarantined((prev) =>
      prev.map((q) =>
        q.quarantine_id === quarantineId
          ? {
              ...q,
              resolution_status: action,
              resolved_target: customColumn ?? (targetTable && targetColumn ? `${targetTable}.${targetColumn}` : undefined),
            }
          : q
      )
    );
  };

  const hasLegacyBulkMatches = proposals.some(p => p.status === 'proposed_high_confidence');
  const mappingDomainOptions = DOMAIN_FILTER_OPTIONS.filter((opt) => opt.key !== 'cross_domain');
  const filteredProposals = domainFilter === 'all'
    ? proposals
    : proposals.filter((p) => inferTableDomain(p.legacy_table) === domainFilter);
  const sortedProposals = [...filteredProposals].sort((a, b) => Number(b.status === 'needs_review') - Number(a.status === 'needs_review'));
  const filteredQuarantined = domainFilter === 'all'
    ? quarantined
    : quarantined.filter((q) => inferTableDomain(q.legacy_table) === domainFilter);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] space-y-3">
        <Loader2 className="w-8 h-8 text-[#14B8A6] animate-spin" />
        <p className="text-xs text-[#94A3B8]">Loading column mapping proposals...</p>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2 text-xs text-[#14B8A6] font-semibold uppercase tracking-wider mb-1">
            <span>Step 4 of 8</span>
            <span>·</span>
            <span>AI Column Mapping</span>
          </div>
          <h1 className="text-2xl font-bold text-[#F1F5F9]">Semantic Schema Mapping & Quarantine</h1>
          <p className="text-xs text-[#94A3B8] mt-1">
            Non-money mappings above 60% confidence are confirmed automatically. Review mappings at 60% or below and confirm money fields individually.
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <button
            onClick={handleRunAgent}
            disabled={runningAgent}
            className="flex items-center space-x-1.5 px-4 py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition disabled:opacity-50"
          >
            {runningAgent ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
            <span>{runningAgent ? 'Mapping with AI...' : 'Run AI Mapping Agent'}</span>
          </button>

          {proposals.length > 0 && (
            <button
              onClick={() => navigate('/validation')}
              className="flex items-center space-x-1.5 px-4 py-2 bg-[#192744] hover:bg-[#243554] border border-[#14B8A6]/40 text-[#14B8A6] font-semibold text-xs rounded transition"
            >
              <span>Proceed to Step 5: Rule Engine</span>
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

      {!mappingMode && liveAIProvider && (
        <p className="rounded-lg border border-[#14B8A6]/40 bg-[#111C33] p-3 text-xs text-[#CBD5E1]">
          <strong className="text-[#5EEAD4]">{liveAIProvider} is available.</strong> Header matching handles clear matches and AI reviews the remaining columns.
        </p>
      )}

      {mappingMode && (
        <p role="status" className="p-3 rounded-lg border border-[#243554] text-xs text-[#94A3B8]">
          Mapping source · {{
            live: 'Header matching + live AI', recorded: 'Header matching + recorded AI', fuzzy: 'Fuzzy baseline',
            cached: 'Legacy fixture lookup', mixed: 'Provider and fallback', fallback: 'Deterministic fallback',
          }[mappingMode]}
          {(mappingMode === 'live' || mappingMode === 'mixed' || mappingMode === 'recorded') &&
            <span className="ml-2 font-semibold text-[#5EEAD4]">
              {proposals.filter(proposal => proposal.reasoning.startsWith('AI suggestion: ')).length} AI suggestions
            </span>}
        </p>
      )}

      {/* Empty State before running */}
      {proposals.length === 0 && quarantined.length === 0 && !runningAgent && (
        <div className="bg-[#111C33] border border-[#243554] rounded-xl p-12 text-center space-y-4">
          <div className="w-12 h-12 rounded-full bg-[#192744] flex items-center justify-center text-[#14B8A6] mx-auto">
            <Cpu className="w-6 h-6" />
          </div>
          <div>
            <h3 className="text-base font-bold text-[#F1F5F9]">Ready to Map Legacy Schemas</h3>
            <p className="text-xs text-[#94A3B8] max-w-md mx-auto mt-1">
              Click "Run AI Mapping Agent" to trigger schema mapping once per table using masked metadata only.
            </p>
          </div>
          <button
            onClick={handleRunAgent}
            className="px-5 py-2.5 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition inline-flex items-center space-x-2"
          >
            <Sparkles className="w-4 h-4" />
            <span>Launch Mapping Agent</span>
          </button>
        </div>
      )}

      {/* Active Mapping Workspace */}
      {(proposals.length > 0 || quarantined.length > 0) && (
        <div className="space-y-4">
          {/* Tabs & Controls */}
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-[#243554] pb-2">
            <div className="flex space-x-3">
              <button
                onClick={() => setActiveTab('mapped')}
                className={`flex items-center space-x-2 px-3 py-1.5 rounded text-xs font-semibold transition ${
                  activeTab === 'mapped'
                    ? 'bg-[#192744] text-[#14B8A6] border border-[#14B8A6]/40'
                    : 'text-[#94A3B8] hover:text-[#F1F5F9]'
                }`}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Mapped Columns ({proposals.length})</span>
              </button>

              <button
                onClick={() => setActiveTab('quarantine')}
                className={`flex items-center space-x-2 px-3 py-1.5 rounded text-xs font-semibold transition ${
                  activeTab === 'quarantine'
                    ? 'bg-[#192744] text-[#FBBF24] border border-[#F59E0B]/40'
                    : 'text-[#94A3B8] hover:text-[#F1F5F9]'
                }`}
              >
                <ShieldAlert className="w-3.5 h-3.5 text-[#FBBF24]" />
                <span>Quarantined Columns ({quarantined.length})</span>
                {quarantined.length > 0 && (
                  <span className="bg-[#F59E0B]/20 text-[#FBBF24] text-[10px] px-1.5 py-0.2 rounded-full font-mono">
                    {quarantined.length}
                  </span>
                )}
              </button>
            </div>

            {activeTab === 'mapped' && hasLegacyBulkMatches && (
              <button
                onClick={handleConfirmAll}
                className="flex items-center space-x-1.5 px-3 py-1.5 bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80] hover:bg-[#22C55E]/25 rounded text-xs font-semibold transition"
              >
                <Check className="w-3.5 h-3.5" />
                <span>Confirm Eligible Matches</span>
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {mappingDomainOptions.map((opt) => {
              const count = opt.key === 'all'
                ? proposals.length + quarantined.length
                : proposals.filter((p) => inferTableDomain(p.legacy_table) === opt.key).length
                  + quarantined.filter((q) => inferTableDomain(q.legacy_table) === opt.key).length;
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

          {/* Mapped Columns Table */}
          {activeTab === 'mapped' && (
            <div className="bg-[#111C33] border border-[#243554] rounded-xl overflow-hidden shadow-lg">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-[#243554] text-left text-xs">
                  <thead className="bg-[#192744] text-[#94A3B8] uppercase text-[10px] font-semibold tracking-wider">
                    <tr>
                      <th scope="col" className="px-4 py-3">Legacy Column</th>
                      <th scope="col" className="px-4 py-3">Canonical STAR Target</th>
                      <th scope="col" className="px-4 py-3 text-center">Confidence</th>
                      <th scope="col" className="px-4 py-3">Agent Reasoning</th>
                      <th scope="col" className="px-4 py-3 text-center">Transform</th>
                      <th scope="col" className="px-4 py-3 text-center">Status</th>
                      <th scope="col" className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#243554]/50">
                    {sortedProposals.map((p) => (
                      <tr key={p.proposal_id} className="hover:bg-[#192744]/40 transition">
                        <td className="px-4 py-3 font-mono font-medium text-[#F1F5F9]">
                          <div className="mb-1 flex items-center gap-1.5">
                            <DomainBadge domain={inferTableDomain(p.legacy_table)} />
                            <span className="text-[#94A3B8] text-[11px]">{p.legacy_table}</span>
                          </div>
                          <span className="text-[#14B8A6]">{p.legacy_column}</span>
                        </td>
                        <td className="px-4 py-3 font-mono text-[11px]">
                          <span className="text-[#94A3B8] block">{p.target_table}</span>
                          <span className="text-[#4ADE80] font-semibold">{p.target_column}</span>
                        </td>
                        <td className="px-4 py-3 text-center">
                          <div className="flex flex-col items-center gap-1">
                            <ConfidenceBadge confidence={p.confidence} reasoning={p.reasoning} />
                            {p.source && (
                              <span
                                data-testid={`source-badge-${p.proposal_id}`}
                                className={`inline-block rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                                  p.source === 'lexical'
                                    ? 'border-[#14B8A6]/40 bg-[#14B8A6]/15 text-[#14B8A6]'
                                    : p.source === 'ai'
                                      ? 'border-[#6366F1]/40 bg-[#6366F1]/15 text-[#A5B4FC]'
                                      : 'border-[#F59E0B]/40 bg-[#F59E0B]/15 text-[#FBBF24]'
                                }`}
                              >
                                {p.source}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-[#94A3B8] text-[11px] max-w-sm break-words">
                          {p.reasoning}
                        </td>
                        <td className="px-4 py-3 text-center font-mono text-[10px]">
                          <span className="px-1.5 py-0.5 rounded bg-[#192744] text-[#94A3B8] border border-[#243554]">
                            {p.transform_hint}
                          </span>
                          <button type="button" onClick={() => void previewMapping(p.proposal_id)}
                            disabled={previews[p.proposal_id] === 'loading'}
                            className="mt-1 block mx-auto text-[#5EEAD4] underline">
                            Preview transform
                          </button>
                          {previews[p.proposal_id] && <TransformResult preview={previews[p.proposal_id]} />}
                        </td>
                        <td className="px-4 py-3 text-center">
                          {p.status === 'confirmed' ? (
                            <span className="inline-flex items-center space-x-1 text-[10px] font-mono px-2 py-0.5 rounded bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80]">
                              <Check className="w-3 h-3" />
                              <span>CONFIRMED</span>
                            </span>
                          ) : (
                            <span className="inline-flex items-center space-x-1 text-[10px] font-mono px-2 py-0.5 rounded bg-[#14B8A6]/15 border border-[#14B8A6]/40 text-[#14B8A6]">
                              <span>{p.requires_explicit_confirmation ? 'CONFIRM MONEY FIELD' : p.status === 'needs_review' ? 'NEEDS REVIEW' : 'PROPOSED'}</span>
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          {p.status !== 'confirmed' && (
                            <button
                              onClick={() => handleConfirmSingle(p.proposal_id)}
                              className="px-2.5 py-1 bg-[#14B8A6]/15 hover:bg-[#14B8A6]/25 border border-[#14B8A6]/40 text-[#14B8A6] rounded text-[11px] font-semibold transition"
                            >
                              Confirm
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Quarantined Columns Table */}
          {activeTab === 'quarantine' && (
            <div className="bg-[#111C33] border border-[#243554] rounded-xl overflow-hidden shadow-lg">
              <div className="p-4 bg-[#192744] border-b border-[#243554] flex items-center justify-between">
                <div>
                  <h3 className="font-semibold text-xs text-[#F1F5F9]">Zero Silent Drops Guarantee</h3>
                  <p className="text-[11px] text-[#94A3B8]">
                    Columns with no proposed mapping are kept here for review and preserved in the audit pack.
                  </p>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-[#243554] text-left text-xs">
                  <thead className="bg-[#192744] text-[#94A3B8] uppercase text-[10px] font-semibold tracking-wider">
                    <tr>
                      <th scope="col" className="px-4 py-3">Legacy Column</th>
                      <th scope="col" className="px-4 py-3">Quarantine Reason</th>
                      <th scope="col" className="px-4 py-3">Sample Pattern</th>
                      <th scope="col" className="px-4 py-3 text-center">Status</th>
                      <th scope="col" className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#243554]/50">
                    {filteredQuarantined.map((q) => (
                      <tr key={q.quarantine_id} className="hover:bg-[#192744]/40 transition">
                        <td className="px-4 py-3 font-mono font-medium text-[#F87171]">
                          <div className="mb-1 flex items-center gap-1.5">
                            <DomainBadge domain={inferTableDomain(q.legacy_table)} />
                            <span className="text-[#94A3B8] text-[11px]">{q.legacy_table}</span>
                          </div>
                          <span>{q.legacy_column}</span>
                        </td>
                        <td className="px-4 py-3 text-[#F1F5F9] text-xs max-w-sm">
                          {q.reason}
                        </td>
                        <td className="px-4 py-3 font-mono text-[10px] text-[#14B8A6]">
                          {q.sample_pattern}
                        </td>
                        <td className="px-4 py-3 text-center font-mono text-[10px]">
                          <span className={`px-2 py-0.5 rounded border ${
                            q.resolution_status === 'PRESERVE_QUARANTINED'
                              ? 'bg-[#192744] border-[#243554] text-[#94A3B8]'
                              : 'bg-[#F59E0B]/15 border-[#F59E0B]/40 text-[#FBBF24]'
                          }`}>
                            {q.resolution_status === 'MAPPED_CUSTOM' ? 'CUSTOM COLUMN' : q.resolution_status}
                          </span>
                          {q.resolved_target && <span className="mt-1 block break-all text-[#94A3B8]">{q.resolved_target}</span>}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            onClick={() => {
                              setSelectedQuarantineCol(q);
                              setDrawerOpen(true);
                            }}
                            className="px-2.5 py-1 bg-[#F59E0B]/15 hover:bg-[#F59E0B]/25 border border-[#F59E0B]/40 text-[#FBBF24] rounded text-[11px] font-semibold transition"
                          >
                            Resolve
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Slide-over Quarantine Drawer */}
      <QuarantineDrawer
        key={drawerOpen ? selectedQuarantineCol?.quarantine_id : "closed"}
        isOpen={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        column={selectedQuarantineCol}
        migrationId={activeMigrationId ?? undefined}
        onResolve={handleResolveQuarantine}
      />
    </div>
  );
};
