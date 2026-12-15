import { formatDollars } from './ControlTotalsTable';
/**
 * DiffCard — Side-by-side comparison of legacy vs. verified proposed data
 * for controller review queue items. Shows legacy payload on left, proposed
 * payload on right, delta variance badge, and approve/reject controls.
 */

import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  Shield,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { DomainBadge } from './DomainBadge';
import { TierBadge } from './TierBadge';
import { PairAdvice } from './PairAdvice';
import { DecisionPreview, DuplicatePairAdvice, ReviewAssistance, ReviewDecision, ReviewItem } from '../api/types';

import { reviewApi } from '../api/client';

interface DiffCardProps {
  item: ReviewItem;
  userRole: string;
  onDecide: (reviewId: string, decision: ReviewDecision) => Promise<void>;
  onSwitchToController?: () => void;
  isFocused: boolean;
}

/** Pretty-print a JSON payload key-value pair. */
const PayloadRow: React.FC<{ label: string; value: unknown }> = ({ label, value }) => {
  if (value === null || value === undefined) return null;
  const display =
    typeof value === 'object'
      ? JSON.stringify(value, null, 2)
      : String(value);
  return (
    <div className="flex justify-between items-start py-1 border-b border-[#243554]/40 last:border-0">
      <span className="text-[11px] text-[#94A3B8] font-medium w-2/5 break-words">{label}</span>
      <span className="text-[11px] text-[#F1F5F9] font-mono w-3/5 break-all text-right whitespace-pre-wrap">
        {display}
      </span>
    </div>
  );
};

/** Render line items (RO lines or GL journal lines) in a compact table. */
const LineItemTable: React.FC<{ items: any[]; type: 'ro' | 'gl' }> = ({ items, type }) => (
  <div className="mt-2 overflow-x-auto">
    <table className="w-full text-[10px] text-[#F1F5F9]">
      <thead>
        <tr className="border-b border-[#243554] text-[#94A3B8]">
          {type === 'ro' ? (
            <>
              <th scope="col" className="text-left py-1 px-1">#</th>
              <th scope="col" className="text-left py-1 px-1">Op Code</th>
              <th scope="col" className="text-right py-1 px-1">Labor</th>
              <th scope="col" className="text-right py-1 px-1">Parts</th>
              <th scope="col" className="text-right py-1 px-1">Total</th>
            </>
          ) : (
            <>
              <th scope="col" className="text-left py-1 px-1">Account</th>
              <th scope="col" className="text-right py-1 px-1">Debit</th>
              <th scope="col" className="text-right py-1 px-1">Credit</th>
              <th scope="col" className="text-left py-1 px-1">Memo</th>
            </>
          )}
        </tr>
      </thead>
      <tbody>
        {items.map((line, i) => (
          <tr key={i} className="border-b border-[#243554]/30">
            {type === 'ro' ? (
              <>
                <td className="py-1 px-1 font-mono">{line.line_num}</td>
                <td className="py-1 px-1">{line.op_code}</td>
                <td className="py-1 px-1 text-right font-mono">{line.labor == null ? "Unparseable" : formatDollars(line.labor)}</td>
                <td className="py-1 px-1 text-right font-mono">{line.parts == null ? "Unparseable" : formatDollars(line.parts)}</td>
                <td className="py-1 px-1 text-right font-mono">{line.total == null ? "Unparseable" : formatDollars(line.total)}</td>
              </>
            ) : (
              <>
                <td className="py-1 px-1">{line.account}</td>
                <td className="py-1 px-1 text-right font-mono">{line.debit == null ? "Unparseable" : formatDollars(line.debit)}</td>
                <td className="py-1 px-1 text-right font-mono">{line.credit == null ? "Unparseable" : formatDollars(line.credit)}</td>
                <td className="py-1 px-1 text-[#94A3B8] truncate max-w-[100px]">{line.memo}</td>
              </>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

export const DiffCard: React.FC<DiffCardProps> = ({ item, userRole, onDecide, onSwitchToController, isFocused }) => {
  const [note, setNote] = useState('');
  const noteInput = useRef<HTMLTextAreaElement>(null);
  const [selectedDecision, setSelectedDecision] = useState<'APPROVED' | 'REJECTED' | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [draftSource, setDraftSource] = useState<'live' | 'deterministic' | null>(null);
  const [draftError, setDraftError] = useState('');
  const [confirmReplace, setConfirmReplace] = useState(false);
  const [assistance, setAssistance] = useState<ReviewAssistance | null>(null);
  const [assisting, setAssisting] = useState(false);
  const [assistError, setAssistError] = useState('');
  async function loadAssistance() {
    setAssisting(true);
    setAssistError('');
    try {
      setAssistance(await reviewApi.assist(item.migration_id, item.review_id));
    } catch (error) {
      setAssistError(error instanceof Error ? error.message : 'Review assistance unavailable.');
    } finally {
      setAssisting(false);
    }
  }
  const [expanded, setExpanded] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [decisionError, setDecisionError] = useState('');
  const [actionType, setActionType] = useState('HOLD_FOR_SOURCE_CORRECTION');
  const [accountCode, setAccountCode] = useState('');
  const [amount, setAmount] = useState('');
  const [preview, setPreview] = useState<{ key: string; result?: DecisionPreview; error?: string }>();
  useEffect(() => { setPreview(undefined); }, [item.status, actionType, amount, accountCode]);
  const previewKey = JSON.stringify([actionType, accountCode, amount, item.status]);
  const currentPreview = preview?.key === previewKey ? preview : undefined;

  const isResolved = item.status !== 'PENDING';
  const isGL = item.rule_id === 'RULE_GL_004';
  const requiresController = item.touches_money || item.tier === 3;
  const isController = userRole === 'controller' || userRole === 'admin';
  const isControllerBlocked = requiresController && !isController;
  const requiresSourceCorrection = item.rule_id === 'UNPARSEABLE_AMOUNT' ||
    (item.rule_id === 'RULE_MONEY_007' && item.entity_table.startsWith('raw_'));
  const canDecide = !isResolved && !isControllerBlocked && !requiresSourceCorrection &&
    (isController || userRole === 'specialist');
  const canReject = canDecide && isController;
  const canSwitchToReject = userRole === 'specialist' && item.tier === 2 && !requiresSourceCorrection && !!onSwitchToController;
  const noteValid = note.trim().length >= 5;
  const isCorrecting = isGL && actionType === 'CONTROLLER_CORRECTING_ENTRY';
  const legacy = item.legacy_payload || {};
  const proposed = item.proposed_payload || {};
  const isHistoricalWarning = item.tier === 2 &&
    (item.rule_id === 'RULE_FK_005_CLOSED' || item.rule_id === 'RULE_FK_005_POST');
  const isDateNormalization = item.tier === 2 && item.rule_id === 'RULE_TYPE_006';
  const isMerge = item.item_type === 'CUSTOMER_DEDUP';
  const roLines = Array.isArray(proposed.line_items) ? proposed.line_items : undefined;
  const glLines = Array.isArray(proposed.journal_lines) ? proposed.journal_lines : undefined;
  const canApplyFix = isHistoricalWarning || isDateNormalization || isMerge || isGL ||
    item.rule_id === 'RULE_RO_008' || (item.rule_id === 'RULE_RO_003' && !!roLines?.length && roLines.every(line => line.total != null));

  function decisionRequest(decision: ReviewDecision['decision']): ReviewDecision {
    return {
      decision,
      note: note.trim(),
      ...(isGL && decision === 'APPROVED' && { action_type: actionType }),
      ...(isCorrecting && decision === 'APPROVED' && {
        resolved_amount: amount.trim(),
        account_code: accountCode.trim(),
      }),
    };
  }

  async function previewDecision(decision: ReviewDecision['decision']) {
    setPreview({ key: previewKey });
    try {
      const result = await reviewApi.preview(item.migration_id, item.review_id, decisionRequest(decision));
      setPreview(previous => previous?.key === previewKey ? { key: previewKey, result } : previous);
    } catch (error) {
      setPreview(previous => previous?.key === previewKey ? {
        key: previewKey, error: error instanceof Error ? error.message : 'Preview failed.',
      } : previous);
    }
  }

  const handleDecide = async (decision: ReviewDecision['decision']) => {
    if (!canDecide || submitting || (decision === 'REJECTED' ? !canReject : !canApplyFix)) return;
    setSelectedDecision(decision);
    if ((requiresController || decision === 'REJECTED') && !noteValid) {
      setDecisionError('Enter a decision note of at least 5 characters.');
      noteInput.current?.focus();
      return;
    }
    if (decision === 'APPROVED' && isCorrecting && (!accountCode.trim() || !/^\d+(\.\d{1,2})?$/.test(amount.trim()))) {
      setDecisionError('Enter an account code and the exact balancing amount.');
      return;
    }
    setDecisionError('');
    setSubmitting(true);
    try {
      await onDecide(item.review_id, decisionRequest(decision));
    } catch (error) {
      setDecisionError(error instanceof Error ? error.message : 'Decision failed.');
    } finally {
      setSubmitting(false);
    }
  };

  async function requestDraft(forceReplace = false) {
    if (!selectedDecision || drafting) return;
    if (note.trim().length > 0 && !forceReplace) {
      setConfirmReplace(true);
      return;
    }
    setConfirmReplace(false);
    setDraftError('');
    setDrafting(true);
    try {
      const res = await reviewApi.draftNote(item.migration_id, item.review_id, {
        decision: selectedDecision,
        ...(isGL && selectedDecision === 'APPROVED' && { action_type: actionType }),
      });
      setNote(res.note);
      setDraftSource(res.source);
      setDecisionError('');
    } catch (error) {
      setDraftError(error instanceof Error ? error.message : 'Note draft unavailable.');
    } finally {
      setDrafting(false);
    }
  }

  const tierColor =
    item.tier === 3
      ? 'border-[#EF4444]/50 bg-[#EF4444]/5'
      : 'border-[#F59E0B]/50 bg-[#F59E0B]/5';

  const finding = typeof legacy.message === 'string' ? legacy.message : isMerge
    ? 'The matching rules grouped these customer records into one proposed customer profile.'
    : 'Compare the source value with the expected value shown above.';
  const approveLabel = isHistoricalWarning ? 'Acknowledge warning' : isDateNormalization
    ? 'Apply date normalization' : isMerge ? 'Approve merge' :
      isGL ? (isCorrecting ? 'Approve correcting entry' : 'Hold for correction') : 'Approve calculated total';

  return (
    <div
      className={`rounded-xl border ${tierColor} ${
        isFocused ? 'ring-2 ring-[#14B8A6]/60' : ''
      } transition-all`}
      data-review-id={item.review_id}
    >
      {/* Header Bar */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#243554]/40">
        <div className="flex flex-wrap items-center gap-2">
          <TierBadge tier={item.tier} touchesMoney={item.touches_money} />
          <DomainBadge domain={item.domain ?? 'core'} relatedDomains={item.related_domains} />
          <span className="text-[11px] text-[#94A3B8]">
            {isHistoricalWarning ? 'Historical link warning' : item.item_type.replace(/_/g, ' ')}
          </span>
          {item.rule_id && (
            <span className="text-[10px] font-mono text-[#94A3B8] bg-[#192744] px-1.5 py-0.5 rounded">
              {item.rule_id}
            </span>
          )}
        </div>
        <div className="flex items-center space-x-2">
          {item.dollar_delta !== '0.00' && (
            <span className="text-xs font-mono font-bold text-[#F87171] bg-[#EF4444]/10 border border-[#EF4444]/30 px-2 py-0.5 rounded">
              Variance: {formatDollars(item.dollar_delta)}
            </span>
          )}
          <button
            aria-expanded={expanded}
            aria-label={expanded ? 'Hide line items' : 'Show line items'}
            onClick={() => setExpanded(!expanded)}
            className="text-[#94A3B8] hover:text-[#F1F5F9] p-1"
            hidden={!roLines && !glLines}
          >
            {expanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </button>
        </div>
      </div>

      {/* Record Reference */}
      <div className="px-4 py-1.5 bg-[#111C33]/40 text-[11px]">
        <span className="text-[#94A3B8]">Entity:</span>{' '}
        <span className="font-mono text-[#F1F5F9]">{item.entity_table}</span>
        <span className="text-[#94A3B8] ml-4">Ref:</span>{' '}
        <span className="font-mono text-[#F1F5F9]">{item.record_ref}</span>
        {isResolved && (
          <span
            className={`ml-4 font-mono font-bold ${
              item.status === 'APPROVED' ? 'text-[#4ADE80]' : 'text-[#F87171]'
            }`}
          >
            {item.status}
          </span>
        )}
      </div>

      {/* Side-by-Side Diff */}
      <div className="grid grid-cols-1 gap-1 md:grid-cols-2">
        {/* Left: Legacy Source */}
        <div className="border-l-2 border-[#EF4444]/30 p-4">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-[#94A3B8] mb-2">
            Legacy DMS Value
          </h4>
          <div className="space-y-0.5">
            {Object.entries(legacy)
              .filter(([k]) => !['sources', 'message'].includes(k))
              .map(([k, v]) => (
                <PayloadRow key={k} label={k} value={v} />
              ))}
          </div>
          {roLines && expanded && <LineItemTable items={roLines} type="ro" />}
          {glLines && expanded && <LineItemTable items={glLines} type="gl" />}
          {/* Legacy source members for dedup */}
          {Array.isArray(legacy.sources) && (
            <div className="mt-2">
              <div className="text-[10px] text-[#94A3B8] font-semibold mb-1">Source Records</div>
              {legacy.sources.map((s: any, i: number) => (
                <div key={i} className="flex justify-between text-[10px] text-[#F1F5F9] font-mono py-0.5 border-b border-[#243554]/30">
                  <span>{s.source}</span>
                  <span>{s.legacy_id}</span>
                  <span>{s.score?.toFixed(1)}%</span>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Right: Verified Proposed */}
        <div className="border-l-2 border-[#14B8A6]/30 p-4">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-[#14B8A6] mb-2">
            Verified / Proposed Value
          </h4>
          <div className="space-y-0.5">
            {Object.entries(proposed)
              .filter(([k]) => !['line_items', 'journal_lines', 'duplicate_advice', 'historical_order'].includes(k))
              .map(([k, v]) => (
                <PayloadRow key={k} label={k} value={v} />
              ))}
          </div>
          {(roLines || glLines) && !expanded && (
            <button
              onClick={() => setExpanded(true)}
              className="mt-2 text-[10px] text-[#14B8A6] hover:underline"
            >
              Show {roLines?.length ?? glLines?.length} line items ▸
            </button>
          )}
        </div>
      </div>

      {Array.isArray(proposed.duplicate_advice) && (
        <details className="px-4 py-2 text-xs text-[#94A3B8]">
          <summary>Duplicate advice · human review required</summary>
          <ul className="mt-2 space-y-1">
            {proposed.duplicate_advice.map((entry, index) => (
              <li key={entry.first_id && entry.second_id ? `${entry.first_id}:${entry.second_id}` : index}>
                {entry.evidence && entry.recommendation
                  ? <PairAdvice pair={entry as DuplicatePairAdvice} />
                  : <>{String(entry.source)} · {String(entry.decision).replace(/_/g, ' ')}</>}
              </li>
            ))}
          </ul>
        </details>
      )}
      <details className="px-4 py-2 text-xs text-[#94A3B8]">
        <summary className="cursor-pointer text-[#14B8A6]">Explain finding</summary>
        <p className="mt-2 text-[#F1F5F9]">{finding}</p>
        {isHistoricalWarning && <p>Acknowledging this warning records your review. It leaves the missing link unresolved.</p>}
      </details>
      {!isResolved && userRole !== 'viewer' && <section className="mx-4 my-2 rounded-lg border border-[#14B8A6]/40 bg-[#111C33] p-3 text-xs">
          <h4 className="mb-1 font-semibold text-[#F1F5F9]">AI review guidance</h4>
          {!assistance && <button type="button" disabled={assisting} onClick={loadAssistance} className="text-[#14B8A6] underline">
            {assisting ? 'Loading review guidance…' : 'Get review guidance'}
          </button>}
          {assistError && <p role="alert">{assistError}</p>}
          {assistance && <div role="status" className="mt-2">
            <p>{assistance.source === 'live' ? 'AI guidance' : 'Rule guidance'} · {assistance.resolution.replace(/_/g, ' ')}</p>
            <p>{assistance.explanation}</p>
            {assistance.observed != null && assistance.expected != null &&
              <p>Observed {formatDollars(assistance.observed)} · Calculated {formatDollars(assistance.expected)}</p>}
          </div>}
        </section>}

      {/* Decision Controls */}
      {!isResolved && (
        <div className="px-4 py-3 border-t border-[#243554]/40 bg-[#111C33]/30">
          {isControllerBlocked && (
            <div className="flex items-center space-x-2 text-[11px] text-[#F59E0B] mb-2">
              <Shield className="w-3.5 h-3.5" />
              <span>This review requires a Controller or Admin.</span>
            </div>
          )}
          {requiresSourceCorrection && <p className="mb-2 text-xs text-[#F59E0B]">Correct the amount in the source before release.</p>}
          {canDecide && !canApplyFix && <p className="mb-2 text-xs text-[#F59E0B]">
            {item.rule_id === 'RULE_FK_005_PRE' || item.rule_id === 'RULE_FK_005_POST'
              ? 'Correct the missing customer or vehicle link in the source and rerun the checks, or reject the repair order to exclude it from export.'
              : 'Correct this record in the source and rerun the checks, or reject it to exclude it from export.'}
          </p>}
          {canDecide && <p className="mb-2 text-xs text-[#94A3B8]">
            {canReject ? (requiresController ? 'Enter a decision note of at least 5 characters. Rejecting excludes the record from export.' : 'Rejecting requires a note of at least 5 characters and excludes the record from export.')
              : 'A Controller or Admin must review any request to reject and exclude this record from export.'}
          </p>}
          {decisionError && <p role="alert" className="mb-2 text-xs text-[#F87171]">{decisionError}</p>}

          {/* GL action type selector */}
          {isGL && canDecide && (
            <div className="mb-2 flex items-center space-x-2">
              <label htmlFor={`action-${item.review_id}`} className="text-xs text-[#94A3B8]">Journal resolution</label>
              <select
                id={`action-${item.review_id}`}
                value={actionType}
                onChange={(e) => setActionType(e.target.value)}
                className="bg-[#192744] border border-[#243554] text-[11px] text-[#F1F5F9] rounded px-2 py-1 focus:border-[#14B8A6] outline-none"
              >
                <option value="CONTROLLER_CORRECTING_ENTRY">Controller Correcting Entry</option>
                <option value="HOLD_FOR_SOURCE_CORRECTION">Hold for Source Correction</option>
              </select>
            </div>
          )}

          {isCorrecting && canDecide && (
            <div className="mb-3 flex flex-wrap gap-3 text-xs">
              <label className="grid gap-1">Account code
                <input value={accountCode} onChange={(e) => setAccountCode(e.target.value)}
                  className="rounded border border-[#243554] bg-[#192744] px-2 py-1 font-mono" />
              </label>
              <label className="grid gap-1">Balancing amount
                <input value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal"
                  className="rounded border border-[#243554] bg-[#192744] px-2 py-1 font-mono" />
              </label>
            </div>
          )}

          {canReject && <div className="mb-3 flex flex-wrap gap-3 text-xs">
            {canApplyFix && <button type="button" onClick={() => void previewDecision('APPROVED')}
              disabled={!!currentPreview && !currentPreview.result && !currentPreview.error}
              className="text-[#5EEAD4] underline disabled:opacity-50">Preview {approveLabel.toLowerCase()}</button>}
            <button type="button" onClick={() => void previewDecision('REJECTED')}
              disabled={!!currentPreview && !currentPreview.result && !currentPreview.error}
              className="text-[#5EEAD4] underline disabled:opacity-50">Preview exclusion</button>
          </div>}
          {currentPreview && <div className="mb-3 rounded border border-[#243554] bg-[#192744] p-3 text-xs" role="status">
            {currentPreview.error ?? (currentPreview.result ? <>
              <p className="font-semibold">Preview · {currentPreview.result.outcome.replace(/_/g, ' ').toLowerCase()}</p>
              <p>{currentPreview.result.record_ref} would leave the pending queue. Tier 3 pending: {currentPreview.result.tier3_before} → {currentPreview.result.tier3_after}.</p>
              <ul className="mt-1 text-[#CBD5E1]">
                {currentPreview.result.amounts.map(row => <li key={`${row.field}.${row.metric}`}>
                  {row.field !== 'Migration' && `${row.field.replace(/_/g, ' ')} · `}
                  {row.metric.replace(/_/g, ' ')}: {formatDollars(row.before)} → {formatDollars(row.after)}
                </li>)}
              </ul>
              {currentPreview.result.findings.length > 0 && <>
                <p className="mt-2 font-semibold">Projected financial rule changes</p>
                <ul className="text-[#CBD5E1]">
                  {currentPreview.result.findings.map(finding => (
                    <li key={`${finding.rule}.${finding.record_ref}`}>
                      {finding.rule} · {finding.record_ref} · {finding.effect}
                      {finding.before_variance != null && ` · ${formatDollars(finding.before_variance)}`}
                      {finding.after_variance != null && ` → ${formatDollars(finding.after_variance)}`}
                    </li>
                  ))}
                </ul>
              </>}
            </> : 'Calculating decision preview…')}
          </div>}

          {/* Decision note */}
          <div className="flex items-start space-x-3">
            <div className="flex-1">
              {canDecide && (
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[#94A3B8]">Draft for:</span>
                    {canApplyFix && (
                      <button
                        type="button"
                        aria-pressed={selectedDecision === 'APPROVED'}
                        onClick={() => setSelectedDecision('APPROVED')}
                        className={`rounded border px-2 py-0.5 font-medium transition ${
                          selectedDecision === 'APPROVED'
                            ? 'border-[#22C55E] bg-[#22C55E]/20 text-[#4ADE80]'
                            : 'border-[#243554] bg-[#192744] text-[#94A3B8] hover:text-[#F1F5F9]'
                        }`}
                      >
                        Approve
                      </button>
                    )}
                    {canReject && (
                      <button
                        type="button"
                        aria-pressed={selectedDecision === 'REJECTED'}
                        onClick={() => setSelectedDecision('REJECTED')}
                        className={`rounded border px-2 py-0.5 font-medium transition ${
                          selectedDecision === 'REJECTED'
                            ? 'border-[#EF4444] bg-[#EF4444]/20 text-[#F87171]'
                            : 'border-[#243554] bg-[#192744] text-[#94A3B8] hover:text-[#F1F5F9]'
                        }`}
                      >
                        Reject
                      </button>
                    )}
                  </div>
                  <button
                    type="button"
                    disabled={!selectedDecision || drafting}
                    onClick={() => void requestDraft(false)}
                    className="rounded border border-[#14B8A6]/40 bg-[#14B8A6]/10 px-2 py-0.5 font-semibold text-[#5EEAD4] hover:bg-[#14B8A6]/20 disabled:opacity-40"
                  >
                    {drafting ? 'Drafting…' : '✨ Draft note'}
                  </button>
                </div>
              )}
              {confirmReplace && (
                <div role="status" className="mb-1.5 flex items-center justify-between gap-2 rounded border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-2.5 py-1 text-[11px] text-[#FBBF24]">
                  <span>Replace your note?</span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void requestDraft(true)}
                      className="font-semibold underline hover:text-[#F1F5F9]"
                    >
                      Replace
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmReplace(false)}
                      className="text-[#94A3B8] hover:text-[#F1F5F9]"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
              {draftError && <p role="alert" className="mb-1 text-[11px] text-[#F87171]">{draftError}</p>}
              <textarea
                ref={noteInput}
                aria-label="Decision note"
                disabled={!canDecide}
                value={note}
                onChange={(e) => { setNote(e.target.value); setDecisionError(''); setConfirmReplace(false); }}
                maxLength={2000}
                placeholder={requiresController ? 'Decision note (required)' : canReject ? 'Decision note (required to reject)' : 'Optional decision note'}
                rows={2}
                className="w-full bg-[#0A1120] border border-[#243554] rounded-lg px-3 py-2 text-xs text-[#F1F5F9] placeholder-[#94A3B8]/50 focus:border-[#14B8A6] outline-none resize-none"
              />
              {draftSource && (
                <p className="text-[10px] text-[#94A3B8] mt-0.5">
                  {draftSource === 'live' ? 'AI draft — edit before submitting' : 'Template draft — edit before submitting'}
                </p>
              )}
              {requiresController && note.length > 0 && !noteValid && (
                <p className="text-[10px] text-[#F87171] mt-0.5">At least 5 characters required</p>
              )}
            </div>
            <div className="flex flex-col space-y-1.5 pt-0.5">
              {canApplyFix && <button
                onClick={() => handleDecide('APPROVED')}
                disabled={!canDecide || submitting}
                data-approve
                className="flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold transition
                  bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80]
                  hover:bg-[#22C55E]/25
                  disabled:opacity-30 disabled:cursor-not-allowed"
                title={isControllerBlocked ? 'Controller or Admin required' : approveLabel}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>{approveLabel}</span>
              </button>}
              <button
                onClick={canSwitchToReject ? onSwitchToController : () => handleDecide('REJECTED')}
                disabled={(!canReject && !canSwitchToReject) || submitting}
                data-reject
                className="flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold transition
                  bg-[#EF4444]/15 border border-[#EF4444]/40 text-[#F87171]
                  hover:bg-[#EF4444]/25
                  disabled:opacity-30 disabled:cursor-not-allowed"
                title={canSwitchToReject ? 'Open Controller sign-in' : !isController ? 'Controller or Admin required' : 'Reject and exclude from export'}
              >
                <XCircle className="w-3.5 h-3.5" />
                <span>{canSwitchToReject ? 'Switch to Controller to reject' : 'Reject & Exclude'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Resolved audit info */}
      {isResolved && (
        <div className="px-4 py-2 border-t border-[#243554]/40 bg-[#111C33]/30 flex items-center space-x-4 text-[10px] text-[#94A3B8]">
          <span>
            <span className="font-semibold">{item.decision}</span> by{' '}
            <span className="font-mono">{item.reviewer_role}:{item.reviewer_id?.slice(0, 8)}</span>
          </span>
          {item.decision_note && <span className="italic truncate max-w-[300px]">"{item.decision_note}"</span>}
          {item.decided_at && <span className="font-mono">{item.decided_at}</span>}
        </div>
      )}
    </div>
  );
};

export default DiffCard;
