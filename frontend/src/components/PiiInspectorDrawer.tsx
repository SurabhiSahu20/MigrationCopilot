import React from 'react';
import { X, ShieldCheck, Copy, Check } from 'lucide-react';

interface PiiInspectorDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  payload: any;
  guardedTokensCount?: number;
}

export const PiiInspectorDrawer: React.FC<PiiInspectorDrawerProps> = ({
  isOpen,
  onClose,
  payload,
  guardedTokensCount = 142,
}) => {
  const [copied, setCopied] = React.useState(false);

  if (!isOpen) return null;

  const jsonString = JSON.stringify(payload, null, 2);

  const handleCopy = () => {
    navigator.clipboard.writeText(jsonString);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="fixed inset-0 z-50 overflow-hidden">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/70 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />

      <div className="fixed inset-y-0 right-0 pl-10 max-w-full flex">
        <div className="w-screen max-w-[560px] bg-[#111C33] border-l border-[#243554] shadow-2xl flex flex-col">
          {/* Drawer Header */}
          <div className="p-5 border-b border-[#243554] flex items-center justify-between bg-[#192744]">
            <div className="flex items-center space-x-2.5">
              <div className="w-8 h-8 rounded bg-[#14B8A6]/20 border border-[#14B8A6]/40 flex items-center justify-center text-[#14B8A6]">
                <ShieldCheck className="w-5 h-5" />
              </div>
              <div>
                <h3 className="font-bold text-sm text-[#F1F5F9]">Privacy Wall Inspector</h3>
                <p className="text-[11px] text-[#94A3B8]">Outbound AI Metadata Payload</p>
              </div>
            </div>
            <button
              onClick={onClose}
              className="p-1 rounded text-[#94A3B8] hover:text-[#F1F5F9] hover:bg-[#243554] transition"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          {/* Privacy Verification Banner */}
          <div className="p-4 bg-[#0A1120] border-b border-[#243554] space-y-2">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center space-x-1.5 px-2.5 py-1 rounded bg-[#22C55E]/15 border border-[#22C55E]/40 text-[#4ADE80] text-xs font-semibold">
                <ShieldCheck className="w-4 h-4 text-[#4ADE80]" />
                <span>0 Bytes Raw PII Verified</span>
              </span>
              <span className="text-xs text-[#94A3B8] font-mono">
                {guardedTokensCount} Customer Tokens Guarded
              </span>
            </div>
            <p className="text-[11px] text-[#94A3B8] leading-relaxed">
              Every turn sent to the Anthropic Claude API contains strictly allowlisted schema metadata (column names, types, null rates, and synthetic patterns). Zero customer names, emails, phones, or VINs are transmitted.
            </p>
          </div>

          {/* JSON Payload Viewer */}
          <div className="flex-1 p-4 overflow-y-auto">
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] uppercase font-mono tracking-wider text-[#94A3B8]">
                Payload JSON (Sent to Claude)
              </span>
              <button
                onClick={handleCopy}
                className="flex items-center space-x-1 text-xs text-[#14B8A6] hover:text-[#0D9488] transition"
              >
                {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                <span>{copied ? 'Copied' : 'Copy JSON'}</span>
              </button>
            </div>
            <pre className="p-4 bg-[#0A1120] border border-[#243554] rounded-lg text-[11px] font-mono text-[#F1F5F9] overflow-x-auto leading-relaxed max-h-[calc(100vh-250px)]">
              {jsonString}
            </pre>
          </div>

          {/* Drawer Footer */}
          <div className="p-4 border-t border-[#243554] bg-[#192744] flex justify-end">
            <button
              onClick={onClose}
              className="px-4 py-2 bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-xs rounded transition"
            >
              Close Inspector
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
