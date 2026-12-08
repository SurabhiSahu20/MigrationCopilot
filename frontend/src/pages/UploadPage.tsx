import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMigration } from '../components/Layout';
import { uploadApi } from '../api/client';
import { StagedTableInfo, SourceClassification } from '../api/types';
import {
  UploadCloud,
  CheckCircle2,
  Sparkles,
  ArrowRight,
  Database,
  AlertCircle
} from 'lucide-react';

const tableOptions = {
  auto: 'Detect from headers',
  raw_customers_sales: 'Sales or general customers',
  raw_customers_service: 'Service customers',
  raw_customers_accounting: 'Accounting customers',
  raw_vehicles: 'Vehicles',
  raw_inventory: 'Vehicle inventory',
  raw_repair_orders: 'Repair orders',
  raw_ro_lines: 'Repair order lines',
  raw_gl_journals: 'GL journal lines',
};

export const UploadPage: React.FC = () => {
  const navigate = useNavigate();
  const { setActiveMigration } = useMigration();
  const [files, setFiles] = useState<{file: File; table: string}[]>([]);
  const [loading, setLoading] = useState(false);
  const [stagedTables, setStagedTables] = useState<StagedTableInfo[]>([]);
  const [classifications, setClassifications] = useState<SourceClassification[]>([]);
  const [migrationId, setMigrationId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [expiredNotice, setExpiredNotice] = useState<string | null>(null);

  useEffect(() => {
    const syncNotice = () => {
      const notice = sessionStorage.getItem('workspace_expired_notice');
      if (notice) {
        setExpiredNotice(notice);
        sessionStorage.removeItem('workspace_expired_notice');
      }
    };
    syncNotice();
    window.addEventListener('migration:workspace-expired', syncNotice);
    return () => window.removeEventListener('migration:workspace-expired', syncNotice);
  }, []);

  const handleLoadSynthetic = async () => {
    setLoading(true);
    setError(null);
    setWarnings([]);
    setExpiredNotice(null);
    try {
      const res = await uploadApi.loadSynthetic();
      setMigrationId(res.migration_id);
      setStagedTables(res.tables);
      setClassifications(res.classifications ?? []);
      setWarnings(res.warnings ?? []);
      setActiveMigration(res.migration_id);
    } catch (err: any) {
      setError(err.message || 'Failed to load synthetic legacy DMS bundle');
    } finally {
      setLoading(false);
    }
  };

  const handleFileUpload = async () => {
    if (!files.length) return;
    setLoading(true);
    setError(null);
    setWarnings([]);
    setExpiredNotice(null);
    try {
      const formData = new FormData();
      files.forEach(({file, table}) => {
        formData.append('files', file);
        formData.append('assignments', table);
      });
      const res = await uploadApi.uploadFiles(formData);
      setFiles([]);
      setMigrationId(res.migration_id);
      setStagedTables(res.tables);
      setClassifications(res.classifications ?? []);
      setWarnings(res.warnings ?? []);
      setActiveMigration(res.migration_id);
    } catch (err: any) {
      setError(err.message || 'Upload failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Step Header */}
      <div>
        <div className="flex items-center space-x-2 text-xs text-[#14B8A6] font-semibold uppercase tracking-wider mb-1">
          <span>Step 1 of 8</span>
          <span>·</span>
          <span>File Ingestion</span>
        </div>
        <h1 className="text-2xl font-bold text-[#F1F5F9]">Ingest Legacy DMS Exports</h1>
        <p className="text-xs text-[#94A3B8] mt-1">
          Upload messy dealership CSV/XLSX spreadsheets or instantly load the 8-table synthetic flaw-injected test bundle into ephemeral in-memory DuckDB.
        </p>
      </div>

      {expiredNotice && (
        <div role="alert" className="p-3 bg-[#F59E0B]/15 border border-[#F59E0B]/40 rounded text-xs text-[#FBBF24] flex items-center space-x-2">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>{expiredNotice}</span>
        </div>
      )}

      {error && (
        <div className="p-3 bg-[#EF4444]/15 border border-[#EF4444]/40 rounded text-xs text-[#F87171] flex items-center space-x-2">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {warnings.length > 0 && (
        <div role="status" className="p-3 bg-[#F59E0B]/15 border border-[#F59E0B]/40 rounded text-xs text-[#FBBF24] space-y-1">
          <div className="font-semibold">File Normalization Warnings</div>
          <ul className="list-disc pl-5 space-y-0.5">
            {warnings.map((warning, idx) => (
              <li key={idx}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Main Ingest Action Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Synthetic Bundle Card (Primary Demo Flow) */}
        <div className="md:col-span-1 bg-[#111C33] border border-[#14B8A6]/40 p-5 rounded-xl shadow-lg flex flex-col justify-between">
          <div>
            <div className="w-9 h-9 rounded-lg bg-[#14B8A6]/20 border border-[#14B8A6]/40 flex items-center justify-center text-[#14B8A6] mb-3">
              <Sparkles className="w-5 h-5" />
            </div>
            <h3 className="font-bold text-sm text-[#F1F5F9]">Load Synthetic Demo Bundle</h3>
            <p className="text-xs text-[#94A3B8] mt-1.5 leading-relaxed">
              One-click ingestion of 8 legacy CSVs (968 rows) with realistic flaw injections across customer, vehicle, service RO, GL journal, and inventory exports.
            </p>
          </div>

          <button
            onClick={handleLoadSynthetic}
            disabled={loading}
            className="mt-6 w-full flex items-center justify-center space-x-2 py-2 px-3 rounded bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs transition disabled:opacity-50"
          >
            <span>{loading ? 'Ingesting into DuckDB...' : 'Load Synthetic Legacy DMS Bundle'}</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Drag-and-Drop Uploader */}
        <div className="md:col-span-2 bg-[#111C33] border border-dashed border-[#243554] hover:border-[#14B8A6]/50 transition rounded-xl p-6 flex flex-col items-center justify-center text-center">
          <div className="w-12 h-12 rounded-full bg-[#192744] flex items-center justify-center text-[#94A3B8] mb-3">
            <UploadCloud className="w-6 h-6 text-[#14B8A6]" />
          </div>
          <h4 className="text-sm font-semibold text-[#F1F5F9]">Upload Custom Dealership Files</h4>
          <p className="text-xs text-[#94A3B8] mt-1 max-w-sm">
            Choose up to seven CSV or XLSX files. Each file can contain up to 100,000 rows, 3,000,000 cells, and 128 columns.
          </p>
          <label className="mt-4 inline-flex items-center space-x-2 px-4 py-2 rounded bg-[#192744] border border-[#243554] text-xs font-medium text-[#F1F5F9] hover:border-[#14B8A6] cursor-pointer transition">
            <span>Choose files</span>
            <input
              type="file"
              multiple
              accept=".csv,.xlsx"
              onChange={(event) => {
                setFiles(Array.from(event.target.files ?? [], file => ({file, table: 'auto'})));
                setError(null);
              }}
              className="hidden"
            />
          </label>
          {files.length > 0 && <div className="mt-4 w-full space-y-2 text-left">
            {files.map(({file, table}, index) => (
              <label key={`${file.name}-${index}`} className="grid gap-1 text-xs sm:grid-cols-2 sm:items-center">
                <span className="truncate">{file.name}</span>
                <select value={table} onChange={event => {
                  const assigned = event.target.value;
                  setFiles(current => current.map((entry, i) => i === index ? {...entry, table: assigned} : entry));
                }} className="rounded border border-[#243554] bg-[#192744] p-2">
                  {Object.entries(tableOptions).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
                </select>
              </label>
            ))}
            <button type="button" disabled={loading} onClick={handleFileUpload}
              className="mt-2 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120]">
              {loading ? 'Staging…' : 'Upload selected files'}
            </button>
          </div>}
        </div>
      </div>

      {/* Staged Tables Preview */}
      {stagedTables.length > 0 && (
        <div className="bg-[#111C33] border border-[#243554] rounded-xl overflow-hidden shadow-lg">
          <div className="p-4 border-b border-[#243554] flex items-center justify-between">
            <div className="flex items-center space-x-2">
              <Database className="w-4 h-4 text-[#14B8A6]" />
              <h3 className="font-semibold text-xs text-[#F1F5F9]">
                Staged Raw Tables in Ephemeral DuckDB {migrationId && <span className="font-mono text-[10px] text-[#94A3B8]">({migrationId})</span>}
              </h3>
              <span className="text-[10px] font-mono bg-[#14B8A6]/20 text-[#14B8A6] px-2 py-0.5 rounded border border-[#14B8A6]/30">
                {stagedTables.length} Tables Loaded
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => navigate('/domains')}
                className="flex items-center space-x-1.5 px-3 py-1.5 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition"
              >
                <span>Proceed to Step 2: Review &amp; Confirm Domains</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-[#243554] text-left text-xs">
              <thead className="bg-[#192744] text-[#94A3B8] uppercase text-[10px] font-semibold tracking-wider">
                <tr>
                  <th scope="col" className="px-4 py-2.5">DuckDB Raw Table</th>
                  <th scope="col" className="px-4 py-2.5 text-right">Row Count</th>
                  <th scope="col" className="px-4 py-2.5">Staged Cryptic Columns</th>
                  <th scope="col" className="px-4 py-2.5 text-center">Detection Verdict</th>
                  <th scope="col" className="px-4 py-2.5 text-center">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#243554]/50">
                {stagedTables.map((t) => {
                  const cls = classifications.find((c) => c.staging_table === t.table_name);
                  const verdictBadge = !cls
                    ? null
                    : cls.verdict === 'DETECTED'
                      ? 'bg-[#22C55E]/15 border-[#22C55E]/40 text-[#4ADE80]'
                      : cls.verdict === 'AMBIGUOUS'
                        ? 'bg-[#F59E0B]/15 border-[#F59E0B]/40 text-[#FBBF24]'
                        : 'bg-[#EF4444]/15 border-[#EF4444]/40 text-[#F87171]';
                  return (
                    <tr key={t.table_name} className="hover:bg-[#192744]/40 transition">
                      <td className="px-4 py-3 font-mono font-medium text-[#14B8A6]">
                        {t.table_name}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-[#F1F5F9]">
                        {t.row_count.toLocaleString()}
                      </td>
                      <td className="px-4 py-3 text-[11px] text-[#94A3B8] font-mono max-w-md truncate">
                        {t.columns.join(', ')}
                      </td>
                      <td className="px-4 py-3 text-center">
                        {cls && verdictBadge ? (
                          <span className="inline-flex items-center gap-1">
                            <span className={`inline-flex items-center text-[10px] font-mono px-2 py-0.5 rounded border ${verdictBadge}`}>
                              {cls.verdict}
                            </span>
                            {cls.collision && (
                              <span className="inline-flex items-center text-[10px] font-mono px-1.5 py-0.5 rounded border bg-[#F59E0B]/15 border-[#F59E0B]/40 text-[#FBBF24]">
                                COLLISION
                              </span>
                            )}
                          </span>
                        ) : (
                          <span className="text-[10px] text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-center">
                        <span className="inline-flex items-center space-x-1 text-[10px] px-2 py-0.5 rounded bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80]">
                          <CheckCircle2 className="w-3 h-3 text-[#4ADE80]" />
                          <span>STAGED</span>
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
