import React from 'react';

export const ProfilePage: React.FC = () => (
  <div className="space-y-4">
    <h1 className="text-xl font-bold text-[#F1F5F9]">Step 2: Profile & PII Masking Wall</h1>
    <p className="text-xs text-[#94A3B8]">Inspect column statistics and the outbound Privacy Wall payload.</p>
  </div>
);

export const MappingPage: React.FC = () => (
  <div className="space-y-4">
    <h1 className="text-xl font-bold text-[#F1F5F9]">Step 3: AI Column Mapping Review</h1>
    <p className="text-xs text-[#94A3B8]">Review Claude's proposed mappings and manage quarantined columns.</p>
  </div>
);

export const ValidationPage: React.FC = () => (
  <div className="space-y-4">
    <h1 className="text-xl font-bold text-[#F1F5F9]">Step 4: Deterministic Validation Findings</h1>
    <p className="text-xs text-[#94A3B8]">100% row scan results across ISO 3779 VIN, odometer, RO sum, and GL balance rules.</p>
  </div>
);

export const DedupPage: React.FC = () => (
  <div className="space-y-4">
    <h1 className="text-xl font-bold text-[#F1F5F9]">Step 5: Cross-Department Customer Deduplication</h1>
    <p className="text-xs text-[#94A3B8]">rapidfuzz candidate clusters with unified profile preview and merge lineage.</p>
  </div>
);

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
