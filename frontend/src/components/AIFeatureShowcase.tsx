import { Cpu, FileText, GitMerge, Lightbulb, Search, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';

const features = [
  { name: 'AI column mapping', description: 'Resolve unfamiliar headers and propose transforms.', path: '/mapping', step: 3, start: 'After upload', icon: Cpu },
  { name: 'AI custom column suggestions', description: 'Propose clean custom archive names for quarantined columns.', path: '/mapping', step: 3, start: 'After upload', icon: Sparkles },
  { name: 'AI duplicate advice', description: 'Compare evidence for a merge and flag uncertain pairs.', path: '/dedup', step: 5, start: 'After validation', icon: GitMerge },
  { name: 'Exception investigator', description: 'Group recurring failures and rank the next checks.', path: '/review-queue', step: 6, start: 'After routing', icon: Search },
  { name: 'AI review guidance', description: 'Explain a finding and suggest an allowed action.', path: '/review-queue', step: 6, start: 'After routing', icon: Lightbulb },
  { name: 'AI decision note drafts', description: 'Draft grounded audit notes for your chosen decision.', path: '/review-queue', step: 6, start: 'After routing', icon: FileText },
];

export function AIFeatureShowcase({ availableStep, provider }: { availableStep: number; provider?: string }) {
  return (
    <section aria-labelledby="ai-showcase" className="rounded-xl border border-[#14B8A6]/40 bg-[#111C33] p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="ai-showcase" className="text-base font-semibold text-[#F1F5F9]">AI assistance across the migration</h2>
        {provider && <span role="status" className="rounded border border-[#14B8A6]/40 px-2 py-1 text-xs text-[#5EEAD4]">{provider} available for this migration</span>}
      </div>
      <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
        {features.map(({ name, description, path, step, start, icon: Icon }) => (
          <article key={name} className="flex gap-2 rounded-lg border border-[#243554] bg-[#0A1120] p-3">
            <Icon className="mt-0.5 size-4 shrink-0 text-[#5EEAD4]" aria-hidden="true" />
            <div>
              <h3 className="text-xs font-semibold text-[#F1F5F9]">
                {availableStep >= step ? <Link to={path} className="underline hover:text-[#5EEAD4]">{name}</Link> : name}
              </h3>
              <p className="mt-1 text-xs text-[#CBD5E1]">{description}</p>
              {availableStep < step && <p className="mt-1 text-[11px] text-[#94A3B8]">{start}</p>}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
