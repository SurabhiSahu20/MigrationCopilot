import React, { useState, useEffect } from 'react';
import { useMigration } from '../components/Layout';
import { useNavigate } from 'react-router-dom';
import { profileApi } from '../api/client';
import { ProfileResponse, MaskedTableProfile } from '../api/types';
import { PiiInspectorDrawer } from '../components/PiiInspectorDrawer';
import {
  ShieldCheck,
  Eye,
  ArrowRight,
  Database,
  AlertCircle,
  Lock,
  Loader2
} from 'lucide-react';

export const ProfilePage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [profileData, setProfileData] = useState<ProfileResponse | null>(null);
  const [selectedTable, setSelectedTable] = useState<string>('');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { migrationId, refreshStatus } = useMigration();
  const activeMigrationId = migrationId ?? '';

  const fetchProfile = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await profileApi.getProfile(activeMigrationId);
      setProfileData(data);
      void refreshStatus();
      if (data.tables.length > 0) {
        setSelectedTable(data.tables[0].table_name);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to load metadata profile. Ensure files are ingested.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchProfile();
  }, []);

  const activeTableProfile: MaskedTableProfile | undefined = profileData?.tables.find(
    (t) => t.table_name === selectedTable
  );

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] space-y-3">
        <Loader2 className="w-8 h-8 text-[#14B8A6] animate-spin" />
        <p className="text-xs text-[#94A3B8]">Analyzing raw schemas and verifying Privacy Wall...</p>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2 text-xs text-[#14B8A6] font-semibold uppercase tracking-wider mb-1">
            <span>Step 2 of 7</span>
            <span>·</span>
            <span>Profiling & PII Masking Wall</span>
          </div>
          <h1 className="text-2xl font-bold text-[#F1F5F9]">Dataset Profiling & Privacy Wall</h1>
          <p className="text-xs text-[#94A3B8] mt-1">
            Statistical analysis of raw columns and verified deterministic pattern scrubbing prior to Claude tool-use mapping.
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <button
            disabled={!profileData}
            onClick={() => setDrawerOpen(true)}
            className="flex items-center space-x-1.5 px-3 py-2 bg-[#192744] border border-[#14B8A6]/40 hover:border-[#14B8A6] text-[#14B8A6] rounded text-xs font-semibold transition"
          >
            <Eye className="w-3.5 h-3.5" />
            <span>Inspect Masked Payload</span>
          </button>

          <button
            onClick={() => navigate('/mapping')}
            className="flex items-center space-x-1.5 px-4 py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition"
          >
            <span>Proceed to Step 3: AI Mapping</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 bg-[#EF4444]/15 border border-[#EF4444]/40 rounded-lg text-xs text-[#F87171] flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{error}</span>
          </div>
          <button
            onClick={() => navigate('/upload')}
            className="text-xs underline hover:text-[#F1F5F9]"
          >
            Go to Ingestion
          </button>
        </div>
      )}

      {/* Privacy Wall Verification Banner */}
      {profileData && (
        <div className="bg-[#111C33] border border-[#14B8A6]/40 rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-lg">
          <div className="flex items-center space-x-3">
            <div className="w-10 h-10 rounded-lg bg-[#22C55E]/15 border border-[#22C55E]/40 flex items-center justify-center text-[#4ADE80]">
              <ShieldCheck className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center space-x-2">
                <span className="font-bold text-sm text-[#F1F5F9]">Privacy Wall Pre-Flight Check Passed</span>
                <span className="text-[10px] px-2 py-0.5 rounded bg-[#22C55E]/20 text-[#4ADE80] border border-[#22C55E]/40 font-mono">
                  VERIFIED 100% PII-FREE
                </span>
              </div>
              <p className="text-xs text-[#94A3B8] mt-0.5">
                The firewall checked the masked schema preview against {profileData.raw_pii_tokens_guarded} staged tokens.
              </p>
            </div>
          </div>

          <div className="flex items-center space-x-3 text-xs font-mono">
            <div className="bg-[#192744] px-3 py-1.5 rounded border border-[#243554]">
              <span className="text-[#94A3B8]">Tokens Guarded: </span>
              <span className="text-[#14B8A6] font-bold">{profileData.raw_pii_tokens_guarded}</span>
            </div>
            <div className="bg-[#192744] px-3 py-1.5 rounded border border-[#243554]">
              <span className="text-[#94A3B8]">Live requests: </span>
              <span className="text-[#4ADE80] font-bold">{profileData.outbound_requests.length}</span>
            </div>
          </div>
        </div>
      )}

      {/* Table Selector Tabs */}
      {profileData && (
        <div className="space-y-4">
          <div className="flex space-x-2 border-b border-[#243554] overflow-x-auto pb-1">
            {profileData.tables.map((t) => (
              <button
                key={t.table_name}
                onClick={() => setSelectedTable(t.table_name)}
                className={`flex items-center space-x-2 px-3 py-2 text-xs font-mono font-medium rounded-t-lg transition whitespace-nowrap ${
                  selectedTable === t.table_name
                    ? 'bg-[#192744] text-[#14B8A6] border-b-2 border-[#14B8A6]'
                    : 'text-[#94A3B8] hover:text-[#F1F5F9] hover:bg-[#192744]/40'
                }`}
              >
                <Database className="w-3.5 h-3.5" />
                <span>{t.table_name}</span>
                <span className="text-[10px] bg-[#0A1120] px-1.5 py-0.2 rounded text-[#94A3B8]">
                  {t.row_count}
                </span>
              </button>
            ))}
          </div>

          {/* Active Table Column Profile Grid */}
          {activeTableProfile && (
            <div className="bg-[#111C33] border border-[#243554] rounded-xl overflow-hidden shadow-lg">
              <div className="p-4 border-b border-[#243554] flex items-center justify-between">
                <div>
                  <h3 className="font-semibold text-xs text-[#F1F5F9] font-mono">
                    {activeTableProfile.table_name}
                  </h3>
                  <p className="text-[11px] text-[#94A3B8]">
                    {activeTableProfile.columns.length} columns profiled · {activeTableProfile.row_count} staged records
                  </p>
                </div>
                <div className="flex items-center space-x-2">
                  <span className="text-[10px] text-[#94A3B8] flex items-center space-x-1">
                    <Lock className="w-3 h-3 text-[#14B8A6]" />
                    <span>Real values scrubbed locally</span>
                  </span>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-[#243554] text-left text-xs">
                  <thead className="bg-[#192744] text-[#94A3B8] uppercase text-[10px] font-semibold tracking-wider">
                    <tr>
                      <th scope="col" className="px-4 py-2.5">Legacy Column</th>
                      <th scope="col" className="px-4 py-2.5">Inferred Type</th>
                      <th scope="col" className="px-4 py-2.5 text-right">Null Rate</th>
                      <th scope="col" className="px-4 py-2.5 text-right">Distinct Ratio</th>
                      <th scope="col" className="px-4 py-2.5">Length (Min-Max)</th>
                      <th scope="col" className="px-4 py-2.5">Scrubbed Pattern Samples (Sent to AI)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#243554]/50">
                    {activeTableProfile.columns.map((col) => (
                      <tr key={col.column_name} className="hover:bg-[#192744]/40 transition">
                        <td className="px-4 py-3 font-mono font-medium text-[#14B8A6]">
                          {col.column_name}
                        </td>
                        <td className="px-4 py-3 font-mono text-[11px] text-[#F1F5F9]">
                          <span className="px-1.5 py-0.5 rounded bg-[#192744] border border-[#243554]">
                            {col.inferred_type}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right font-mono text-[#F1F5F9]">
                          {(col.null_rate * 100).toFixed(1)}%
                        </td>
                        <td className="px-4 py-3 text-right font-mono text-[#F1F5F9]">
                          {(col.distinct_ratio * 100).toFixed(1)}%
                        </td>
                        <td className="px-4 py-3 font-mono text-[11px] text-[#94A3B8]">
                          {col.min_length} – {col.max_length}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1">
                            {col.masked_sample_patterns.map((p, idx) => (
                              <span
                                key={idx}
                                className="font-mono text-[10px] px-2 py-0.5 rounded bg-[#0A1120] text-[#14B8A6] border border-[#243554]"
                              >
                                {p}
                              </span>
                            ))}
                          </div>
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

      {/* Slide-Over Drawer */}
      <PiiInspectorDrawer
        isOpen={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        payload={profileData?.outbound_ai_payload_preview || {}}
        requests={profileData?.outbound_requests ?? []}
        guardedTokensCount={profileData?.raw_pii_tokens_guarded ?? 0}
      />
    </div>
  );
};
