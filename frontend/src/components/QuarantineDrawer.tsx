import React, { useState } from 'react';
import { X, ShieldAlert, CheckCircle, Archive } from 'lucide-react';

import type { QuarantinedColumn, ResolveQuarantineRequest } from '../api/types';

interface QuarantineDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  column: QuarantinedColumn | null;
  onResolve: (quarantineId: string, action: ResolveQuarantineRequest['action'], targetTable?: string, targetColumn?: string, customColumn?: string) => Promise<void>;
}

export const QuarantineDrawer: React.FC<QuarantineDrawerProps> = ({
  isOpen,
  onClose,
  column,
  onResolve,
}) => {
  const [selectedTarget, setSelectedTarget] = useState('');
  const [loading, setLoading] = useState(false);
  const [customColumn, setCustomColumn] = useState(column?.resolution_status === 'MAPPED_CUSTOM' ? column.resolved_target ?? '' : '');
  const [error, setError] = useState('');

  if (!isOpen || !column) return null;

  const targetOptions = [
    { label: 'customers_unified.address', table: 'customers_unified', col: 'address' },
    { label: 'repair_orders.status', table: 'repair_orders', col: 'status' },
    { label: 'ro_lines.description', table: 'ro_lines', col: 'description' },
    { label: 'gl_journals.description', table: 'gl_journals', col: 'description' },
  ];

  const resolve = async (action: ResolveQuarantineRequest['action']) => {
    setError('');
    setLoading(true);
    const [targetTable, targetColumn] = selectedTarget.split('.');
    try {
      await onResolve(
        column.quarantine_id, action,
        action === 'MAPPED_MANUALLY' ? targetTable : undefined,
        action === 'MAPPED_MANUALLY' ? targetColumn : undefined,
        action === 'MAPPED_CUSTOM' ? customColumn.trim() : undefined,
      );
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the resolution.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-hidden">
      <div className="absolute inset-0 bg-black/70 backdrop-blur-sm transition-opacity" onClick={onClose} />
      <div className="fixed inset-y-0 right-0 pl-10 max-w-full flex">
        <div className="w-screen max-w-[520px] bg-[#111C33] border-l border-[#243554] shadow-2xl flex flex-col overflow-y-auto justify-between">
          <div>
            {/* Header */}
            <div className="p-5 border-b border-[#243554] flex items-center justify-between bg-[#192744]">
              <div className="flex items-center space-x-2.5">
                <div className="w-8 h-8 rounded bg-[#F59E0B]/20 border border-[#F59E0B]/40 flex items-center justify-center text-[#FBBF24]">
                  <ShieldAlert className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-sm text-[#F1F5F9]">Quarantine Column Resolution</h3>
                  <p className="text-[11px] font-mono text-[#14B8A6]">{column.legacy_table}.{column.legacy_column}</p>
                </div>
              </div>
              <button onClick={onClose} className="p-1 rounded text-[#94A3B8] hover:text-[#F1F5F9]">
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Content Details */}
            <div className="p-5 space-y-4">
              <div className="p-3 bg-[#0A1120] border border-[#243554] rounded-lg space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">AI Exclusion Reason</div>
                <p className="text-xs text-[#F1F5F9] leading-relaxed">{column.reason}</p>
              </div>

              <div className="grid grid-cols-2 gap-3 text-xs font-mono">
                <div className="p-3 bg-[#192744] border border-[#243554] rounded-lg">
                  <span className="text-[#94A3B8] block text-[10px] uppercase">Sample Pattern</span>
                  <span className="text-[#14B8A6]">{column.sample_pattern}</span>
                </div>
                <div className="p-3 bg-[#192744] border border-[#243554] rounded-lg">
                  <span className="text-[#94A3B8] block text-[10px] uppercase">Current Status</span>
                  <span className="text-[#FBBF24]">{column.resolution_status}</span>
                </div>
              </div>

              {/* Resolution Option 1: Map to STAR Target */}
              <div className="p-4 bg-[#192744]/40 border border-[#243554] rounded-xl space-y-3">
                <div className="flex items-center space-x-2 text-xs font-bold text-[#F1F5F9]">
                  <CheckCircle className="w-4 h-4 text-[#14B8A6]" />
                  <span>Option A: Override & Map to STAR Field</span>
                </div>
                <select
                  value={selectedTarget}
                  onChange={(e) => setSelectedTarget(e.target.value)}
                  className="w-full bg-[#0A1120] border border-[#243554] text-xs text-[#F1F5F9] rounded p-2 focus:border-[#14B8A6]"
                >
                  <option value="">Select Target Field...</option>
                  {targetOptions.map((opt) => (
                    <option key={opt.label} value={opt.label}>{opt.label}</option>
                  ))}
                </select>
                <button
                  onClick={() => void resolve('MAPPED_MANUALLY')}
                  disabled={!selectedTarget || loading}
                  className="w-full py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition disabled:opacity-50"
                >
                  Confirm Manual Remap
                </button>
              </div>

              <form className="p-4 bg-[#192744]/40 border border-[#243554] rounded-xl space-y-2"
                onSubmit={event => { event.preventDefault(); void resolve('MAPPED_CUSTOM'); }}>
                <label htmlFor="custom-column-name" className="text-xs font-bold text-[#F1F5F9]">Map to a custom column</label>
                <p className="text-[11px] text-[#94A3B8]">Use lowercase letters, numbers and underscores. The signed reconciliation report JSON preserves its original values.</p>
                <input id="custom-column-name" value={customColumn} placeholder="legacy_note"
                  onChange={event => setCustomColumn(event.target.value)} maxLength={63}
                  className="w-full bg-[#0A1120] border border-[#243554] text-xs rounded p-2" />
                <button type="submit" disabled={loading || !/^[a-z][a-z0-9_]{0,62}$/.test(customColumn.trim())}
                  className="w-full rounded bg-[#14B8A6] py-2 text-xs font-semibold text-[#0A1120] disabled:opacity-50">
                  Save Custom Column
                </button>
              </form>
              {error && <p role="alert" className="text-xs text-[#F87171]">{error}</p>}

              {/* Resolution Option 2: Preserve Quarantined */}
              <div className="p-4 bg-[#192744]/40 border border-[#243554] rounded-xl space-y-3">
                <div className="flex items-center space-x-2 text-xs font-bold text-[#F1F5F9]">
                  <Archive className="w-4 h-4 text-[#FBBF24]" />
                  <span>Option B: Preserve in Audit Pack</span>
                </div>
                <p className="text-[11px] text-[#94A3B8]">
                  Keeps the column and its disposition listed in the signed reconciliation report.
                </p>
                <button
                  onClick={() => void resolve('PRESERVE_QUARANTINED')}
                  disabled={loading}
                  className="w-full py-2 bg-[#192744] hover:bg-[#243554] border border-[#243554] text-[#F1F5F9] font-medium text-xs rounded transition"
                >
                  Keep Quarantined & Preserve in Audit Pack
                </button>
              </div>
            </div>
          </div>

          <div className="p-4 border-t border-[#243554] bg-[#192744] flex justify-end">
            <button onClick={onClose} className="px-4 py-2 text-xs text-[#94A3B8] hover:text-[#F1F5F9]">
              Cancel
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
