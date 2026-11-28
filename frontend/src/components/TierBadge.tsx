import React from 'react';
import { CheckCircle, Zap, ShieldAlert, LockKeyhole } from 'lucide-react';

interface TierBadgeProps {
  tier: 1 | 2 | 3;
  touchesMoney?: boolean;
}

export const TierBadge: React.FC<TierBadgeProps> = ({ tier, touchesMoney = false }) => {
  return (
    <div className="inline-flex items-center space-x-1.5">
      {tier === 1 && (
        <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80]">
          <CheckCircle className="w-3 h-3 text-[#4ADE80]" />
          <span>TIER 1 · AUTO-APPLIED</span>
        </span>
      )}
      {tier === 2 && (
        <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-[#F59E0B]/15 border border-[#F59E0B]/40 text-[#FBBF24]">
          <Zap className="w-3 h-3 text-[#FBBF24]" />
          <span>TIER 2 · ONE-CLICK APPROVE</span>
        </span>
      )}
      {tier === 3 && (
        <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-[#EF4444]/15 border border-[#EF4444]/40 text-[#F87171]">
          <ShieldAlert className="w-3 h-3 text-[#F87171]" />
          <span>TIER 3 · HUMAN REVIEW</span>
        </span>
      )}
      {touchesMoney && (
        <span className="inline-flex items-center space-x-0.5 px-1.5 py-0.5 rounded text-[10px] font-mono font-bold bg-[#F59E0B]/20 border border-[#F59E0B]/40 text-[#FBBF24]">
          <LockKeyhole className="w-3 h-3" aria-hidden="true" />
          <span>$ MONEY GATE</span>
        </span>
      )}
    </div>
  );
};
