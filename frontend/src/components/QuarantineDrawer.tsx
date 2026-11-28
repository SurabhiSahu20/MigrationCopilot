import React, { useState } from 'react';
import { X, ShieldAlert, CheckCircle, Archive } from 'lucide-react';

interface QuarantinedColumnItem {
  quarantine_id: string;
  legacy_table: string;
  legacy_column: string;
  reason: string;
  sample_pattern: string;
  null_rate: number;
  resolution_status: string;
  resolved_target?: string;
}

interface QuarantineDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  column: QuarantinedColumnItem | null;
  onResolve: (quarantineId: string, action: string, targetTable?: string, targetColumn?: string) => Promise<void>;
}

export const QuarantineDrawer: React.FC<QuarantineDrawerProps> = ({
  isOpen,
  onClose,
  column,
  onResolve,
}) => {
  const [selectedTarget, setSelectedTarget] = useState('');
  const [loading, setLoading] = useState(false);

  if (!isOpen || !column) return null;

  const targetOptions = [
    { label: 'customers_unified.address', table: 'customers_unified', col: 'address' },
    { label: 'repair_orders.status', table: 'repair_orders', col: 'status' },
    { label: 'ro_lines.description', table: 'ro_lines', col: 'description' },
    { label: 'gl_journals.description', table: 'gl_journals', col: 'description' },
  ];

  const handleManualMap = async () => {
    if (!selectedTarget) return;
    setLoading(true);
    const [tbl, col] = selectedTarget.split('.');
    try {
      await onResolve(column.quarantine_id, 'MAPPED_MANUALLY', tbl, col);
      onClose();
    } finally {
      setLoading(false);
    }
  };

  const handlePreserve = async () => {
    setLoading(true);
    try {
      await onResolve(column.quarantine_id, 'PRESERVE_QUARANTINED');
      onClose();
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-hidden">
      <div className="absolute inset-0 bg-black/70 backdrop-blur-sm transition-opacity" onClick={onClose} />
      <div className="fixed inset-y-0 right-0 pl-10 max-w-full flex">
        <div className="w-screen max-w-[520px] bg-[#111C33] border-l border-[#243554] shadow-2xl flex flex-col justify-between">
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
                  onClick={handleManualMap}
                  disabled={!selectedTarget || loading}
                  className="w-full py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition disabled:opacity-50"
                >
                  Confirm Manual Remap
                </button>
              </div>

              {/* Resolution Option 2: Preserve Quarantined */}
              <div className="p-4 bg-[#192744]/40 border border-[#243554] rounded-xl space-y-3">
                <div className="flex items-center space-x-2 text-xs font-bold text-[#F1F5F9]">
                  <Archive className="w-4 h-4 text-[#FBBF24]" />
                  <span>Option B: Preserve in Audit Pack</span>
                </div>
                <p className="text-[11px] text-[#94A3B8]">
                  Keeps the column quarantined. Its contents will be archived into Section 3 of the final signed Reconciliation Report with zero data loss.
                </p>
                <button
                  onClick={handlePreserve}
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
