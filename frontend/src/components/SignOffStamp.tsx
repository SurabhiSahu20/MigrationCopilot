import { Check, Copy, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { ReportSignoff } from '../api/types';

export function SignOffStamp({ signoff }: { signoff: ReportSignoff }) {
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'failed'>('idle');

  async function copyHash() {
    try {
      await navigator.clipboard.writeText(signoff.manifest_sha256);
      setCopyStatus('copied');
    } catch {
      setCopyStatus('failed');
    }
  }

  return (
    <section aria-labelledby="signoff-heading" className="rounded-lg border border-[#14B8A6] bg-[#14B8A6]/5 p-4 ring-1 ring-inset ring-[#14B8A6]/25">
      <h2 id="signoff-heading" className="flex items-center gap-2 text-sm font-bold uppercase text-[#4ADE80]">
        <ShieldCheck className="size-5" /> Controller signed &amp; verified
      </h2>
      <p className="mt-2 text-sm">{signoff.controller_name} · {signoff.signed_by_role}</p>
      <time className="text-xs text-[#94A3B8]" dateTime={signoff.signed_at_utc}>{signoff.signed_at_utc} UTC</time>
      <dl className="mt-3 space-y-2 text-xs">
        <div><dt className="text-[#94A3B8]">Manifest SHA-256</dt><dd className="select-all break-all font-mono">{signoff.manifest_sha256}</dd></div>
        <div><dt className="text-[#94A3B8]">HMAC-SHA256 signature</dt><dd className="select-all break-all font-mono">{signoff.signature_hex}</dd></div>
      </dl>
      <button className="mt-3 inline-flex items-center gap-2 rounded border border-[#14B8A6]/50 px-3 py-1.5 text-xs text-[#14B8A6]" onClick={copyHash}>
        {copyStatus === 'copied' ? <Check className="size-4" /> : <Copy className="size-4" />} Copy hash
      </button>
      <span role="status" className="ml-2 text-xs text-[#94A3B8]">
        {copyStatus === 'copied' ? 'Copied' : copyStatus === 'failed' ? 'Select the hash to copy it.' : ''}
      </span>
    </section>
  );
}
