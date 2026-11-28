import { useEffect, useRef, useState } from 'react';
import { Check, Copy, ShieldCheck, X } from 'lucide-react';
import { OutboundMappingRequest } from '../api/types';

interface PiiInspectorDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  payload: unknown;
  requests: OutboundMappingRequest[];
  guardedTokensCount: number;
}

export function PiiInspectorDrawer({ isOpen, onClose, payload, requests, guardedTokensCount }: PiiInspectorDrawerProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [selected, setSelected] = useState(0);
  const [copyStatus, setCopyStatus] = useState<'ready' | 'copied' | 'failed'>('ready');
  const captured = requests[selected] ?? requests[0];
  const json = JSON.stringify(captured?.request ?? payload, null, 2);

  useEffect(() => {
    if (isOpen) dialog.current?.showModal();
    else dialog.current?.close();
  }, [isOpen]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(json);
      setCopyStatus('copied');
    } catch {
      setCopyStatus('failed');
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="privacy-inspector-title"
      className="fixed inset-y-0 right-0 left-auto m-0 max-h-[100dvh] h-[100dvh] w-full max-w-[560px] border-l border-[#243554] bg-[#111C33] text-[#F1F5F9] backdrop:bg-black/70">
      <div className="flex h-full flex-col">
        <header className="flex items-center justify-between gap-3 border-b border-[#243554] bg-[#192744] p-4">
          <h2 id="privacy-inspector-title" className="flex items-center gap-2 font-semibold">
            <ShieldCheck className="size-5 text-[#14B8A6]" /> Privacy Wall Inspector
          </h2>
          <button aria-label="Close Inspector" onClick={onClose} className="rounded p-2 text-[#94A3B8] hover:bg-[#243554] hover:text-[#F1F5F9]">
            <X className="size-5" />
          </button>
        </header>
        <div className="space-y-3 border-b border-[#243554] bg-[#0A1120] p-4">
          <p className="text-sm text-[#4ADE80]">{guardedTokensCount} staged tokens checked</p>
          {captured ? (
            <label className="flex flex-wrap items-center gap-2 text-xs">
              Outbound request
              <select value={String(Math.min(selected, requests.length - 1))}
                onChange={(event) => { setSelected(Number(event.target.value)); setCopyStatus('ready'); }}
                className="rounded border border-[#243554] bg-[#192744] p-2">
                {requests.map((item, index) => <option key={`${item.legacy_table}-${item.turn}`} value={index}>
                  {item.legacy_table} · turn {item.turn}
                </option>)}
              </select>
            </label>
          ) : <p className="text-xs text-[#94A3B8]">No live request was captured. This preview shows the masked schema metadata.</p>}
        </div>
        <div className="flex min-h-0 flex-1 flex-col p-4">
          <div className="mb-2 flex items-center justify-between gap-2 text-xs">
            <h3 className="font-mono text-[#94A3B8]">{captured ? 'Outbound request JSON' : 'Masked metadata preview'}</h3>
            <button onClick={copy} className="flex items-center gap-1 rounded px-2 py-1 text-[#14B8A6] hover:bg-[#192744]">
              {copyStatus === 'copied' ? <Check className="size-4" /> : <Copy className="size-4" />}
              {copyStatus === 'copied' ? 'Copied' : 'Copy JSON'}
            </button>
          </div>
          {copyStatus === 'failed' && <p role="status" className="mb-2 text-xs text-[#FBBF24]">Select the JSON to copy it.</p>}
          <pre className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-[#243554] bg-[#0A1120] p-3 font-mono text-[11px] leading-relaxed">{json}</pre>
        </div>
      </div>
    </dialog>
  );
}
