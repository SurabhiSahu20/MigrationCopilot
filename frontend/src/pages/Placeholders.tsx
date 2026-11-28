import React from 'react';

export const ReviewQueuePage: React.FC = () => (
  <div className="space-y-4">
    <h1 className="text-xl font-bold text-[#F1F5F9]">Step 6: Controller Review Queue</h1>
    <p className="text-xs text-[#94A3B8]">Side-by-side diff inspection and controller resolution of financial exceptions.</p>
  </div>
);

export const ReportPage: React.FC = () => (
  <div className="space-y-4">
    <h1 className="text-xl font-bold text-[#F1F5F9]">Step 7: Reconciliation Report & Sign-Off</h1>
    <p className="text-xs text-[#94A3B8]">Control totals, HMAC-SHA256 tamper-evident sign-off, and STAR CSV package export.</p>
  </div>
);
