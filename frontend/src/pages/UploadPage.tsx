import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMigration } from '../components/Layout';
import { AIFeatureShowcase } from '../components/AIFeatureShowcase';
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

const requiredFields: Record<Exclude<keyof typeof tableOptions, 'auto'>, string[]> = {
  raw_customers_sales: ['unified_customer_id', 'customer_deposit'],
  raw_customers_service: ['unified_customer_id', 'balance_due'],
  raw_customers_accounting: ['unified_customer_id', 'customer_deposit', 'balance_due'],
  raw_vehicles: ['vin'],
  raw_inventory: ['stock_number', 'vin', 'vehicle_cost', 'floor_plan_balance'],
  raw_repair_orders: ['ro_id', 'status', 'ro_total', 'balance_due'],
  raw_ro_lines: ['ro_line_id', 'ro_id', 'labor_amount', 'parts_amount', 'line_total'],
  raw_gl_journals: ['journal_entry_id', 'debit_amount', 'credit_amount'],
};

function UploadFormatGuide() {
  return (
    <section aria-labelledby="upload-format-title" className="mt-4 w-full rounded-lg border border-[#243554] bg-[#0A1120] p-4 text-left text-xs text-[#CBD5E1]">
      <h5 id="upload-format-title" className="text-sm font-semibold text-[#F1F5F9]">File format requirements</h5>
      <ol className="mt-2 list-decimal space-y-1.5 pl-5">
        <li>Put the column names on row 1. Remove report titles, dates, and blank rows above the headers.</li>
        <li>Give every column a unique, nonempty name. Remove unnamed columns and trailing separators.</li>
        <li>Keep the same number of fields in each data row. In a comma-separated CSV, quote a value containing a comma, such as <code>"Smith, Alex"</code>.</li>
        <li>Use one source table per file. If auto-detection is ambiguous, select the table from the dropdown next to your file.</li>
      </ol>

      <p className="mt-3 font-semibold text-[#F1F5F9]">Example for Sales or general customers</p>
      <pre className="mt-1 overflow-x-auto rounded border border-[#243554] bg-[#111C33] p-2 text-[#5EEAD4]"><code>{
        'unified_customer_id,first_name,last_name,customer_deposit\nS-0001,Alex,Patel,0.00'
      }</code></pre>

      <dl className="mt-3 grid gap-x-4 gap-y-2 sm:grid-cols-2">
        <div><dt className="font-semibold text-[#F1F5F9]">CSV</dt><dd>UTF-8 or Windows-1252. Comma, semicolon, pipe, or tab separators.</dd></div>
        <div><dt className="font-semibold text-[#F1F5F9]">XLSX</dt><dd>One worksheet with headers on row 1.</dd></div>
        <div><dt className="font-semibold text-[#F1F5F9]">File limits</dt><dd>32 MiB per file and 64 MiB per upload. Up to 8 files per batch.</dd></div>
        <div><dt className="font-semibold text-[#F1F5F9]">Data limits</dt><dd>Up to 100,000 data rows, 3,000,000 cells, and 128 columns per file. Up to 32,768 characters per cell.</dd></div>
      </dl>

      <details className="mt-3 border-t border-[#243554] pt-3">
        <summary className="cursor-pointer font-semibold text-[#5EEAD4]">Required fields for each source table</summary>
        <p className="mt-2">Use these header names when creating a file, or map equivalent legacy headers to these fields after upload. The migration checks require these mappings.</p>
        <table className="mt-2 w-full text-left">
          <thead>
            <tr className="border-b border-[#243554] text-[#F1F5F9]">
              <th scope="col" className="pb-1 pr-3">Source table</th>
              <th scope="col" className="pb-1">Required fields</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(requiredFields).map(([source, fields]) => (
              <tr key={source} className="border-b border-[#243554]/50 last:border-0">
                <th scope="row" className="py-1.5 pr-3 align-top font-medium">{tableOptions[source as keyof typeof requiredFields]}</th>
                <td className="py-1.5 align-top">
                  {fields.map((field, index) => <React.Fragment key={field}>
                    {index > 0 && ', '}<code className="break-words text-[#5EEAD4]">{field}</code>
                  </React.Fragment>)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2">Use plain decimal amounts such as <code>25.00</code>, ISO dates such as <code>2026-06-25</code>, and 17-character VINs. Repair order lines reference the matching <code>ro_id</code>. Journal lines for the same entry share a <code>journal_entry_id</code>.</p>
      </details>
    </section>
  );
}

export const UploadPage: React.FC = () => {
  const navigate = useNavigate();
  const { setActiveMigration, availableStep, liveAIProvider } = useMigration();
  const [files, setFiles] = useState<{file: File; table: string}[]>([]);
  const [loading, setLoading] = useState(false);
  const [stagedTables, setStagedTables] = useState<StagedTableInfo[]>([]);
  const [classifications, setClassifications] = useState<SourceClassification[]>([]);
  const [migrationId, setMigrationId] = useState<string | null>(null);
  const [fileMigrationId, setFileMigrationId] = useState<string>();
  const [syntheticUpload, setSyntheticUpload] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [atCapacity, setAtCapacity] = useState(false);
  const [workspaceIds, setWorkspaceIds] = useState<string[] | null>(null);
  const [lookupPending, setLookupPending] = useState(false);
  const [lookupFailed, setLookupFailed] = useState(false);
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

  const findWorkspaces = async () => {
    setLookupPending(true);
    setLookupFailed(false);
    try {
      setWorkspaceIds(await uploadApi.listOwnWorkspaces());
    } catch {
      setLookupFailed(true);
    } finally {
      setLookupPending(false);
    }
  };

  const handleLoadSynthetic = async () => {
    setLoading(true);
    setError(null);
    setWarnings([]);
    setExpiredNotice(null);
    setAtCapacity(false);
    setWorkspaceIds(null);
    setLookupFailed(false);
    try {
      const res = await uploadApi.loadSynthetic();
      setFileMigrationId(undefined);
      setMigrationId(res.migration_id);
      setStagedTables(res.tables);
      setClassifications(res.classifications ?? []);
      setWarnings(res.warnings ?? []);
      setActiveMigration(res.migration_id);
    } catch (err: any) {
      setAtCapacity(err.status === 429);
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
    setAtCapacity(false);
    setWorkspaceIds(null);
    setLookupFailed(false);
    try {
      const formData = new FormData();
      files.forEach(({file, table}) => {
        formData.append('files', file);
        formData.append('assignments', table);
      });
      if (syntheticUpload) formData.append('synthetic_upload', 'true');
      const res = await uploadApi.uploadFiles(formData, fileMigrationId);
      setFileMigrationId(res.migration_id);
      setFiles([]);
      setSyntheticUpload(false);
      setMigrationId(res.migration_id);
      setStagedTables(res.tables);
      setClassifications(res.classifications ?? []);
      setWarnings(res.warnings ?? []);
      setActiveMigration(res.migration_id);
    } catch (err: any) {
      setAtCapacity(err.status === 429);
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
          Upload CSV or XLSX files, or load the synthetic demo bundle. Files are staged in a temporary DuckDB workspace.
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
        <div role="alert" className="p-3 bg-[#EF4444]/15 border border-[#EF4444]/40 rounded text-xs text-[#F87171] flex items-center space-x-2">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {atCapacity && (
        <section aria-labelledby="resume-workspace" className="rounded-lg border border-[#243554] bg-[#111C33] p-4 text-xs text-[#CBD5E1]">
          <h2 id="resume-workspace" className="text-sm font-semibold text-[#F1F5F9]">Resume an existing migration</h2>
          <p className="mt-1">Open a workspace you already created to continue without using another slot.</p>
          <button type="button" onClick={findWorkspaces} disabled={lookupPending}
            className="mt-2 rounded border border-[#14B8A6]/50 px-3 py-2 font-semibold text-[#5EEAD4] disabled:opacity-50">
            {lookupPending ? 'Finding workspaces…' : 'Find my workspaces'}
          </button>
          {lookupFailed && <p role="status" className="mt-2">Could not load your workspaces. Try again.</p>}
          {workspaceIds?.length === 0 && <p role="status" className="mt-2">No resumable workspaces found. Try again when a workspace slot becomes available.</p>}
          {workspaceIds && workspaceIds.length > 0 && (
            <ul className="mt-2 space-y-1">
              {workspaceIds.map(id => (
                <li key={id}>
                  <button type="button" className="rounded px-2 py-1 font-medium text-[#5EEAD4] hover:bg-[#192744]"
                    onClick={() => { setActiveMigration(id); navigate('/domains'); }}>
                    Resume {id}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <AIFeatureShowcase availableStep={availableStep} provider={liveAIProvider} />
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
              Use the built-in sample to test mapping, validation, and the review queue with known data issues.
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
          <UploadFormatGuide />
          <label className="mt-4 inline-flex items-center space-x-2 px-4 py-2 rounded bg-[#192744] border border-[#243554] text-xs font-medium text-[#F1F5F9] hover:border-[#14B8A6] cursor-pointer transition">
            <span>Choose files</span>
            <input
              type="file"
              multiple
              accept=".csv,.xlsx"
              onChange={(event) => {
                setFiles(Array.from(event.target.files ?? [], file => ({file, table: 'auto'})));
                setSyntheticUpload(false);
                event.target.value = '';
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
            <label className="flex gap-2 rounded-lg border border-[#14B8A6]/40 bg-[#0A1120] p-3 text-xs">
              <input type="checkbox" checked={syntheticUpload} onChange={event => setSyntheticUpload(event.target.checked)}
                className="mt-0.5 size-4 accent-[#14B8A6]" />
              <span>
                <strong className="block text-[#F1F5F9]">Use live AI for these synthetic files</strong>
                <span className="mt-1 block text-[#94A3B8]">Select only for fictional test data with no real customer or confidential information. The provider receives masked metadata. Select this for every batch in this migration.</span>
              </span>
            </label>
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
