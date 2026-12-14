import React from 'react';

interface ConfidenceBadgeProps {
  confidence: number;
  reasoning?: string;
  quarantined?: boolean;
}

export const ConfidenceBadge: React.FC<ConfidenceBadgeProps> = ({
  confidence,
  reasoning,
  quarantined = false,
}) => {
  const pct = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(confidence * 100);

  if (quarantined) {
    return (
      <div className="relative group inline-block">
        <span className="inline-flex items-center space-x-1.5 px-2 py-0.5 rounded text-[11px] font-mono font-medium bg-[#EF4444]/15 border border-[#EF4444]/40 text-[#F87171]">
          <span className="w-1.5 h-1.5 rounded-full bg-[#EF4444]"></span>
          <span>QUARANTINED</span>
        </span>
        {reasoning && (
          <div className="absolute bottom-full mb-1 left-0 hidden group-hover:block z-20 w-64 p-2 bg-[#192744] border border-[#243554] rounded shadow-lg text-[11px] text-[#F1F5F9]">
            {reasoning}
          </div>
        )}
      </div>
    );
  }

  if (confidence > 0.60) {
    return (
      <div className="relative group inline-block">
        <span className="inline-flex items-center space-x-1.5 px-2 py-0.5 rounded text-[11px] font-mono font-medium bg-[#14B8A6]/15 border border-[#14B8A6]/40 text-[#14B8A6]">
          <span className="w-1.5 h-1.5 rounded-full bg-[#14B8A6]"></span>
          <span>{pct}%</span>
        </span>
        {reasoning && (
          <div className="absolute bottom-full mb-1 left-0 hidden group-hover:block z-20 w-64 p-2 bg-[#192744] border border-[#243554] rounded shadow-lg text-[11px] text-[#F1F5F9]">
            {reasoning}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="relative group inline-block">
      <span className="inline-flex items-center space-x-1.5 px-2 py-0.5 rounded text-[11px] font-mono font-medium bg-[#F59E0B]/15 border border-[#F59E0B]/40 text-[#FBBF24]">
        <span className="w-1.5 h-1.5 rounded-full bg-[#F59E0B]"></span>
        <span>{pct}% · REVIEW</span>
      </span>
      {reasoning && (
        <div className="absolute bottom-full mb-1 left-0 hidden group-hover:block z-20 w-64 p-2 bg-[#192744] border border-[#243554] rounded shadow-lg text-[11px] text-[#F1F5F9]">
          {reasoning}
        </div>
      )}
    </div>
  );
};
