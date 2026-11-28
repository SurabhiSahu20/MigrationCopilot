/**
 * DiffCard — Side-by-side comparison of legacy vs. verified proposed data
 * for controller review queue items. Shows legacy payload on left, proposed
 * payload on right, delta variance badge, and approve/reject controls.
 */

import React, { useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  AlertTriangle,
  DollarSign,
  Shield,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { ReviewItem } from '../api/types';

interface DiffCardProps {
  item: ReviewItem;
  userRole: string;
  onDecide: (
    reviewId: string,
    decision: string,
    decisionNote: string,
    resolvedAmount?: number,
    actionType?: string
  ) => Promise<void>;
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
              <th className="text-left py-1 px-1">#</th>
              <th className="text-left py-1 px-1">Op Code</th>
              <th className="text-right py-1 px-1">Labor</th>
              <th className="text-right py-1 px-1">Parts</th>
              <th className="text-right py-1 px-1">Total</th>
            </>
          ) : (
            <>
              <th className="text-left py-1 px-1">Account</th>
              <th className="text-right py-1 px-1">Debit</th>
              <th className="text-right py-1 px-1">Credit</th>
              <th className="text-left py-1 px-1">Memo</th>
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
                <td className="py-1 px-1 text-right font-mono">${(line.labor || 0).toFixed(2)}</td>
                <td className="py-1 px-1 text-right font-mono">${(line.parts || 0).toFixed(2)}</td>
                <td className="py-1 px-1 text-right font-mono">${(line.total || 0).toFixed(2)}</td>
              </>
            ) : (
              <>
                <td className="py-1 px-1">{line.account}</td>
                <td className="py-1 px-1 text-right font-mono">${(line.debit || 0).toFixed(2)}</td>
                <td className="py-1 px-1 text-right font-mono">${(line.credit || 0).toFixed(2)}</td>
                <td className="py-1 px-1 text-[#94A3B8] truncate max-w-[100px]">{line.memo}</td>
              </>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

export const DiffCard: React.FC<DiffCardProps> = ({ item, userRole, onDecide, isFocused }) => {
  const [note, setNote] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [actionType, setActionType] = useState<string>('ACCEPT_CALCULATED');

  const isResolved = item.status !== 'PENDING';
  const canDecide =
    !isResolved &&
    (item.touches_money || item.tier === 3
      ? ['controller', 'admin'].includes(userRole)
      : true);
  const isMoneyBlocked =
    !isResolved &&
    (item.touches_money || item.tier === 3) &&
    !['controller', 'admin'].includes(userRole);
  const noteValid = note.trim().length >= 5;

  const handleDecide = async (decision: string) => {
    if (!noteValid || submitting) return;
    setSubmitting(true);
    try {
      await onDecide(
        item.review_id,
        decision,
        note.trim(),
        undefined,
        item.rule_id === 'RULE_GL_004' ? actionType : undefined
      );
    } finally {
      setSubmitting(false);
    }
  };

  const tierColor =
    item.tier === 3
      ? 'border-[#EF4444]/50 bg-[#EF4444]/5'
      : 'border-[#F59E0B]/50 bg-[#F59E0B]/5';
  const tierLabel = item.tier === 3 ? 'Tier 3 · Blocker' : 'Tier 2 · One-Click';

  const legacy = item.legacy_payload || {};
  const proposed = item.proposed_payload || {};
  const hasROLines = Array.isArray(proposed.line_items);
  const hasGLLines = Array.isArray(proposed.journal_lines);

  return (
    <div
      className={`rounded-xl border ${tierColor} ${
        isFocused ? 'ring-2 ring-[#14B8A6]/60' : ''
      } transition-all`}
      data-review-id={item.review_id}
    >
      {/* Header Bar */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#243554]/40">
        <div className="flex items-center space-x-3">
          <span
            className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded ${
              item.tier === 3
                ? 'bg-[#EF4444]/20 text-[#F87171]'
                : 'bg-[#F59E0B]/20 text-[#FBBF24]'
            }`}
          >
            {tierLabel}
          </span>
          <span className="text-[11px] font-mono text-[#94A3B8]">{item.item_type}</span>
          {item.rule_id && (
            <span className="text-[10px] font-mono text-[#94A3B8] bg-[#192744] px-1.5 py-0.5 rounded">
              {item.rule_id}
            </span>
          )}
        </div>
        <div className="flex items-center space-x-2">
          {item.touches_money && (
            <span className="flex items-center space-x-1 text-[10px] text-[#F87171] font-semibold">
              <DollarSign className="w-3 h-3" />
              <span>MONEY</span>
            </span>
          )}
          {Math.abs(item.dollar_delta) > 0 && (
            <span className="text-xs font-mono font-bold text-[#F87171] bg-[#EF4444]/10 border border-[#EF4444]/30 px-2 py-0.5 rounded">
              Δ ${Math.abs(item.dollar_delta).toFixed(2)}
            </span>
          )}
          <button
            onClick={() => setExpanded(!expanded)}
            className="text-[#94A3B8] hover:text-[#F1F5F9] p-1"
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
      <div className="grid grid-cols-2 divide-x divide-[#243554]/40">
        {/* Left: Legacy Source */}
        <div className="p-4">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-[#94A3B8] mb-2">
            Legacy Source
          </h4>
          <div className="space-y-0.5">
            {Object.entries(legacy)
              .filter(([k]) => k !== 'sources')
              .map(([k, v]) => (
                <PayloadRow key={k} label={k} value={v} />
              ))}
          </div>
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
        <div className="p-4">
          <h4 className="text-[10px] font-semibold uppercase tracking-wider text-[#14B8A6] mb-2">
            Verified Proposed
          </h4>
          <div className="space-y-0.5">
            {Object.entries(proposed)
              .filter(([k]) => !['line_items', 'journal_lines'].includes(k))
              .map(([k, v]) => (
                <PayloadRow key={k} label={k} value={v} />
              ))}
          </div>
          {hasROLines && expanded && (
            <LineItemTable items={proposed.line_items} type="ro" />
          )}
          {hasGLLines && expanded && (
            <LineItemTable items={proposed.journal_lines} type="gl" />
          )}
          {(hasROLines || hasGLLines) && !expanded && (
            <button
              onClick={() => setExpanded(true)}
              className="mt-2 text-[10px] text-[#14B8A6] hover:underline"
            >
              Show {hasROLines ? proposed.line_items.length : proposed.journal_lines.length} line items ▸
            </button>
          )}
        </div>
      </div>

      {/* Decision Controls */}
      {!isResolved && (
        <div className="px-4 py-3 border-t border-[#243554]/40 bg-[#111C33]/30">
          {isMoneyBlocked && (
            <div className="flex items-center space-x-2 text-[11px] text-[#F59E0B] mb-2">
              <Shield className="w-3.5 h-3.5" />
              <span>Requires Dealership Controller — Specialist access blocked (RULE_MONEY_007)</span>
            </div>
          )}

          {/* GL action type selector */}
          {item.rule_id === 'RULE_GL_004' && canDecide && (
            <div className="mb-2 flex items-center space-x-2">
              <span className="text-[10px] text-[#94A3B8]">Action:</span>
              <select
                value={actionType}
                onChange={(e) => setActionType(e.target.value)}
                className="bg-[#192744] border border-[#243554] text-[11px] text-[#F1F5F9] rounded px-2 py-1 focus:border-[#14B8A6] outline-none"
              >
                <option value="ACCEPT_CALCULATED">Accept Calculated</option>
                <option value="CONTROLLER_CORRECTING_ENTRY">Controller Correcting Entry</option>
                <option value="HOLD_FOR_SOURCE_CORRECTION">Hold for Source Correction</option>
              </select>
            </div>
          )}

          {/* Decision note */}
          <div className="flex items-start space-x-3">
            <div className="flex-1">
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Decision note (min 5 chars) — required for audit trail..."
                rows={2}
                className="w-full bg-[#0A1120] border border-[#243554] rounded-lg px-3 py-2 text-xs text-[#F1F5F9] placeholder-[#94A3B8]/50 focus:border-[#14B8A6] outline-none resize-none"
              />
              {note.length > 0 && note.length < 5 && (
                <p className="text-[10px] text-[#F87171] mt-0.5">At least 5 characters required</p>
              )}
            </div>
            <div className="flex flex-col space-y-1.5 pt-0.5">
              <button
                onClick={() => handleDecide('APPROVED')}
                disabled={!canDecide || !noteValid || submitting}
                className="flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold transition
                  bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80]
                  hover:bg-[#22C55E]/25
                  disabled:opacity-30 disabled:cursor-not-allowed"
                title={isMoneyBlocked ? 'Controller required' : 'Approve'}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Approve</span>
              </button>
              <button
                onClick={() => handleDecide('REJECTED')}
                disabled={!canDecide || !noteValid || submitting}
                className="flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold transition
                  bg-[#EF4444]/15 border border-[#EF4444]/40 text-[#F87171]
                  hover:bg-[#EF4444]/25
                  disabled:opacity-30 disabled:cursor-not-allowed"
                title={isMoneyBlocked ? 'Controller required' : 'Reject'}
              >
                <XCircle className="w-3.5 h-3.5" />
                <span>Reject</span>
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
