import { FormEvent, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, Download, FileCheck, Lock, ShieldCheck, Trash2 } from 'lucide-react';
import { reportApi } from '../api/client';
import { ReportPreview, ReportSignoff } from '../api/types';
import { ControlTotalsTable, formatDollars } from '../components/ControlTotalsTable';
import { DomainBadge } from '../components/DomainBadge';
import { useMigration } from '../components/Layout';
import { SignOffStamp } from '../components/SignOffStamp';
import { useAuth } from '../context/AuthContext';

const primary = 'inline-flex items-center gap-2 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120] enabled:hover:bg-[#0D9488] disabled:opacity-45';
const secondary = 'inline-flex items-center gap-2 rounded border border-[#243554] bg-[#192744] px-3 py-2 text-xs enabled:hover:border-[#14B8A6] disabled:opacity-45';
const dialogStyle = 'm-auto w-[calc(100%-2rem)] max-w-md rounded-xl border border-[#243554] bg-[#111C33] p-6 text-[#F1F5F9] backdrop:bg-black/70';

export function ReportPage() {
  const { user } = useAuth();
  const { migrationId, clearActiveMigration, refreshStatus } = useMigration();
  const reportId = migrationId ?? localStorage.getItem('last_signed_migration_id');
  const [report, setReport] = useState<ReportPreview | null>(null);
  const [error, setError] = useState('');
  const [dialogError, setDialogError] = useState('');
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState('');
  const [attested, setAttested] = useState(false);
  const [downloadConfirmed, setDownloadConfirmed] = useState(false);
  const signDialog = useRef<HTMLDialogElement>(null);
  const wipeDialog = useRef<HTMLDialogElement>(null);
  const canManage = user?.role === 'controller' || user?.role === 'admin';

  useEffect(() => {
    setReport(null);
    setError('');
    if (!reportId) return;
    let active = true;
    reportApi.preview(reportId)
      .then((result) => {
        if (!active) return;
        if (result.signoff) localStorage.setItem('last_signed_migration_id', reportId);
        setReport(result);
      })
      .catch((reason) => { if (active) setError(reason.message); });
    return () => { active = false; };
  }, [reportId]);

  async function sign(event: FormEvent) {
    event.preventDefault();
    if (!reportId || !attested || !name.trim() || busy) return;
    setBusy(true);
    setDialogError('');
    try {
      const stamp = await reportApi.signoff(reportId, name);
      localStorage.setItem('last_signed_migration_id', reportId);
      setReport((previous) => previous && { ...previous, signoff: stamp });
      signDialog.current?.close();
      await refreshStatus();
    } catch (reason) {
      setDialogError(reason instanceof Error ? reason.message : 'Sign-off failed.');
    } finally {
      setBusy(false);
    }
  }

  async function download(artifact: keyof ReportSignoff['download_urls']) {
    if (!report?.signoff || !reportId) return;
    const filename = artifact === 'bundle' ? `${reportId}_migration_package.zip` : `reconciliation_report.${artifact}`;
    setBusy(true);
    setError('');
    try {
      await reportApi.download(report.signoff.download_urls[artifact], filename);
      if (artifact === 'bundle') setReport((previous) => previous && { ...previous, downloaded: true });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Download failed.');
    } finally {
      setBusy(false);
    }
  }

  async function wipe(event: FormEvent) {
    event.preventDefault();
    if (!reportId || !downloadConfirmed || busy) return;
    setBusy(true);
    setDialogError('');
    try {
      await reportApi.wipe(reportId);
      setReport((previous) => previous && { ...previous, wiped: true });
      clearActiveMigration(reportId);
      wipeDialog.current?.close();
    } catch (reason) {
      setDialogError(reason instanceof Error ? reason.message : 'Workspace wipe failed.');
    } finally {
      setBusy(false);
    }
  }

  if (!reportId) {
    return (
      <div className="space-y-3">
        <h1 className="text-xl font-semibold">Reconciliation &amp; Sign-Off</h1>
        <p className="text-sm text-[#94A3B8]">Upload legacy files or load the synthetic bundle to start a reconciliation.</p>
        <Link to="/upload" className={primary}>Start new migration</Link>
      </div>
    );
  }

  if (!report) return <p role={error ? 'alert' : 'status'} className="text-sm">{error || 'Loading reconciliation report…'}</p>;

  const totals = report.control_totals;
  const exceptions = report.quarantined_fields_and_exceptions;

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-[#14B8A6]">Step 8 of 8</p>
          <h1 className="mt-1 text-xl font-semibold">Reconciliation &amp; Sign-Off</h1>
        </div>
        {canManage && !report.signoff && (
          <button className={primary} disabled={!totals.can_release || busy} onClick={() => {
            setAttested(false);
            setDialogError('');
            signDialog.current?.showModal();
          }}>
            <FileCheck className="size-4" /> Sign &amp; Export Package
          </button>
        )}
      </header>
      {error && <p role="alert" className="text-sm text-[#F87171]">{error}</p>}
      {!totals.can_release && !report.signoff && (
        <div className="rounded-lg border border-[#EF4444]/40 bg-[#EF4444]/10 p-4 text-sm text-[#F87171]">
          <div className="flex items-center gap-2 font-semibold"><Lock className="size-4" /> Export locked</div>
          <p className="mt-1">Unexplained dollars {formatDollars(totals.unexplained_dollars)} · {totals.tier3_pending_count} pending Tier 3</p>
          {totals.unsigned_domains && totals.unsigned_domains.length > 0 && (
            <p className="mt-1 text-xs">
              Unsigned domains: {totals.unsigned_domains.join(', ')} ·{' '}
              <Link to="/domains" className="underline text-[#14B8A6]">Sign off domains</Link>
            </p>
          )}
          {totals.blockers.length > 0 && <ul className="mt-2 space-y-1 text-xs">
            {totals.blockers.map((blocker, index) => (
              <li key={index} className="flex items-center gap-2">
                <AlertTriangle className="size-3" /> {blocker.code} {blocker.table} {blocker.field ?? blocker.fields?.join(', ')} {blocker.record_ref}
              </li>
            ))}
          </ul>}
        </div>
      )}

      <ControlTotalsTable summary={totals} domains={report.domains} />
      {exceptions.narrative && <p className="text-sm text-[#94A3B8]">{exceptions.narrative}</p>}

      {report.domains && Object.keys(report.domains).length > 0 && (
        <section aria-labelledby="per-domain-report-heading" className="space-y-3">
          <h2 id="per-domain-report-heading" className="text-sm font-semibold">Per-Domain Reconciliation &amp; Sign-Off</h2>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {Object.entries(report.domains).map(([domainName, section]) => {
              const clean = section.unexplained_dollars === '0.00';
              return (
                <div key={domainName} className="rounded-lg border border-[#243554] bg-[#111C33] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <DomainBadge domain={domainName} />
                      <span className="text-xs font-mono text-[#94A3B8]">
                        {section.record_counts.total_source_rows} src · {section.record_counts.total_target_rows} canonical
                      </span>
                    </div>
                    {section.signoff ? (
                      <span className="inline-flex items-center gap-1 rounded border border-[#22C55E]/40 bg-[#22C55E]/15 px-2 py-0.5 text-[10px] font-semibold text-[#4ADE80]">
                        <ShieldCheck className="size-3" />
                        Signed by {section.signoff.signed_by_user} ({section.signoff.signed_by_role})
                      </span>
                    ) : (
                      <span className="rounded border border-[#F59E0B]/40 bg-[#F59E0B]/15 px-2 py-0.5 text-[10px] font-semibold text-[#FBBF24]">
                        Unsigned
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex gap-3 font-mono">
                      <span className="text-[#4ADE80]">T1: {section.findings_summary.tier1}</span>
                      <span className="text-[#FBBF24]">T2: {section.findings_summary.tier2}</span>
                      <span className="text-[#F87171]">T3: {section.findings_summary.tier3}</span>
                    </div>
                    <span className={`font-mono font-semibold ${clean ? 'text-[#4ADE80]' : 'text-[#F87171]'}`}>
                      Unexplained: {formatDollars(section.unexplained_dollars)}
                    </span>
                  </div>

                  {section.signoff && (
                    <div className="font-mono text-[10px] text-[#94A3B8]">
                      Manifest {section.signoff.domain_manifest_sha256.slice(0, 12)} · {section.signoff.signed_at_utc}
                    </div>
                  )}

                  {!report.summary_only && (
                    <details className="border-t border-[#243554] pt-2 text-xs">
                      <summary className="cursor-pointer text-[#14B8A6]">
                        Domain decisions ({section.decisions.length})
                      </summary>
                      {section.decisions.length > 0 ? (
                        <ul className="mt-2 divide-y divide-[#243554]">
                          {section.decisions.map((decision, idx) => (
                            <li key={idx} className="py-1.5">
                              <div className="font-mono">{decision.entity_table} · {decision.record_ref} · {decision.rule_id} · {decision.status}</div>
                              {decision.decision_note && <div className="text-[#94A3B8]">{decision.decision_note}</div>}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="mt-2 text-[#94A3B8]">No domain review decisions recorded.</p>
                      )}
                    </details>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      {report.cross_domain && (
        <section aria-labelledby="cross-domain-report-heading" className="rounded-lg border border-[#243554] bg-[#111C33] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 id="cross-domain-report-heading" className="text-sm font-semibold">Cross-Domain Checks</h2>
              <DomainBadge domain="cross_domain" />
            </div>
            <span className="text-xs font-mono text-[#94A3B8]">
              {report.cross_domain.findings.length} findings · {report.cross_domain.decisions.length} decisions
            </span>
          </div>
          {report.cross_domain.findings.length === 0 ? (
            <p className="text-xs text-[#94A3B8]">No cross-domain findings recorded.</p>
          ) : (
            <ul className="divide-y divide-[#243554] text-xs">
              {report.cross_domain.findings.map((finding, index) => (
                <li key={index} className="space-y-1 py-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-[#F1F5F9]">{finding.rule_id}</span>
                      <DomainBadge domain="cross_domain" relatedDomains={finding.related_domains} />
                      <span className="font-mono text-[#94A3B8]">T{finding.tier} · {finding.entity_table} · {finding.record_ref}</span>
                    </div>
                    <span className={`font-mono ${finding.delta_amount === '0.00' ? 'text-[#94A3B8]' : 'text-[#F87171]'}`}>
                      {formatDollars(finding.delta_amount)}
                    </span>
                  </div>
                  <p className="text-[#94A3B8]">{finding.message}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {!report.summary_only && <><details className="rounded-lg border border-[#243554] bg-[#111C33] p-4">
        <summary className="cursor-pointer text-sm font-semibold">Merge lineage · {report.merge_lineage.length} source records</summary>
        <ul className="mt-3 divide-y divide-[#243554] text-xs">
          {report.merge_lineage.map((row) => (
            <li key={`${row.unified_customer_id}:${row.legacy_source_table}:${row.legacy_customer_id}`} className="grid grid-cols-2 gap-2 py-2 font-mono md:grid-cols-4">
              <span>{row.legacy_source_table} · {row.legacy_customer_id}</span>
              <span>{row.unified_customer_id}</span><span>{row.match_score.toFixed(1)}%</span><span>{row.status}</span>
            </li>
          ))}
        </ul>
      </details>

      <details className="rounded-lg border border-[#243554] bg-[#111C33] p-4">
        <summary className="cursor-pointer text-sm font-semibold">Quarantined fields &amp; exceptions</summary>
        <p className="mt-3 text-xs text-[#94A3B8]">{exceptions.void_order_count} VOID orders excluded from revenue</p>
        <ul className="mt-2 divide-y divide-[#243554] text-xs">
          {exceptions.quarantined_fields.map((field) => (
            <li key={`${field.legacy_table}:${field.legacy_column}`} className="py-2">
              <div className="font-mono">{field.legacy_table}.{field.legacy_column} · {(100 * field.fill_rate).toFixed(1)}% filled · {field.resolution_status}</div>
              <div className="text-[#94A3B8]">{field.reason}</div>
            </li>
          ))}
          {exceptions.decisions.map((decision, index) => (
            <li key={index} className="py-2">
              <div className="font-mono">{decision.entity_table} · {decision.record_ref} · {decision.rule_id} · {decision.status}</div>
              {decision.decision_note && <div className="text-[#94A3B8]">{decision.decision_note}</div>}
            </li>
          ))}
          {exceptions.financial_exclusions.map((item) => (
            <li key={`${item.entity_table}:${item.record_ref}:${item.field}`} className="py-2 font-mono">
              {item.entity_table} · {item.record_ref} · {item.field} · {formatDollars(item.amount)} excluded
            </li>
          ))}
        </ul>
      </details>

      </>}
      {report.signoff && (
        <>
          <SignOffStamp signoff={report.signoff} />
          {canManage && <div className="flex flex-wrap gap-2">
            <button className={primary} disabled={busy} onClick={() => download('bundle')}><Download className="size-4" /> Download STAR bundle</button>
            <button className={secondary} disabled={busy} onClick={() => download('pdf')}><Download className="size-4" /> Report PDF</button>
            <button className={secondary} disabled={busy} onClick={() => download('json')}><Download className="size-4" /> Report JSON</button>
            {canManage && !report.wiped && (
              <button className={`${secondary} text-[#F87171]`} disabled={!report.downloaded || busy} onClick={() => {
                setDownloadConfirmed(false);
                setDialogError('');
                wipeDialog.current?.showModal();
              }}><Trash2 className="size-4" /> Wipe workspace</button>
            )}
          </div>}
        </>
      )}

      {report.wiped && (
        <div role="status" className="flex flex-wrap items-center gap-3 rounded-lg border border-[#22C55E]/30 bg-[#22C55E]/10 p-4 text-sm text-[#4ADE80]">
          <CheckCircle2 className="size-5" /> Temporary workspace wiped.
          {user?.role !== 'viewer' && <Link to="/upload" className={secondary}>Start new migration</Link>}
        </div>
      )}

      <dialog ref={signDialog} aria-labelledby="sign-dialog-title" className={dialogStyle}>
        <form onSubmit={sign} className="space-y-4">
          <h2 id="sign-dialog-title" className="font-semibold">Controller Sign-Off</h2>
          <p className="text-sm text-[#94A3B8]">Unexplained dollars {formatDollars(totals.unexplained_dollars)} · {totals.tier3_pending_count} pending Tier 3</p>
          <label className="grid gap-1 text-sm">Controller full name
            <input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} className="rounded border border-[#243554] bg-[#0A1120] px-3 py-2" />
          </label>
          <label className="flex gap-2 text-sm">
            <input type="checkbox" checked={attested} onChange={(event) => setAttested(event.target.checked)} />
            I certify all financial exceptions have been reviewed.
          </label>
          {dialogError && <p role="alert" className="text-xs text-[#F87171]">{dialogError}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" className={secondary} disabled={busy} onClick={() => signDialog.current?.close()}>Cancel</button>
            <button type="submit" className={primary} disabled={!attested || !name.trim() || busy}>Sign &amp; export</button>
          </div>
        </form>
      </dialog>
      <dialog ref={wipeDialog} aria-labelledby="wipe-dialog-title" className={dialogStyle}>
        <form onSubmit={wipe} className="space-y-4">
          <h2 id="wipe-dialog-title" className="font-semibold">Wipe temporary workspace</h2>
          <p className="text-sm text-[#94A3B8]">Delete the in-memory DuckDB data and temporary staging for {reportId}. The signed bundle stays available for download.</p>
          <label className="flex gap-2 text-sm">
            <input type="checkbox" checked={downloadConfirmed} onChange={(event) => setDownloadConfirmed(event.target.checked)} />
            I have downloaded the signed bundle.
          </label>
          {dialogError && <p role="alert" className="text-xs text-[#F87171]">{dialogError}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" className={secondary} disabled={busy} onClick={() => wipeDialog.current?.close()}>Cancel</button>
            <button type="submit" className={`${secondary} text-[#F87171]`} disabled={!downloadConfirmed || busy}>Wipe workspace</button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
