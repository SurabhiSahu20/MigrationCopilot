import { useState } from 'react';
import { reviewApi } from '../api/client';
import type { Investigation, ReviewItem } from '../api/types';

interface Props {
  migrationId: string;
  domain: string;
  items: ReviewItem[];
  onOpen: (item: ReviewItem) => void;
  externalResult?: Investigation;
  onResult?: (result: Investigation) => void;
}

export function ExceptionInvestigator({ migrationId, domain, items, onOpen, externalResult, onResult }: Props) {
  const [result, setResult] = useState<Investigation>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const byId = new Map(items.map(item => [item.review_id, item]));
  const activeResult = result ?? externalResult;

  async function run() {
    setLoading(true);
    setError('');
    try {
      const data = await reviewApi.investigate(migrationId, domain);
      setResult(data);
      onResult?.(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Investigation unavailable.');
    } finally {
      setLoading(false);
    }
  }

  return <section className="space-y-3 rounded-lg border border-[#14B8A6]/40 bg-[#111C33] p-4" aria-labelledby="investigator-title">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 id="investigator-title" className="text-sm font-semibold text-[#F1F5F9]">AI exception investigator</h2>
      <button type="button" onClick={() => void run()} disabled={loading}
        className="rounded bg-[#14B8A6] px-3 py-1.5 text-xs font-semibold text-[#0A1120] disabled:opacity-50">
        {loading ? 'Investigating…' : 'Investigate pending findings'}
      </button>
    </div>
    {!activeResult && <p className="text-xs text-[#CBD5E1]">Group similar findings, compare the shared evidence, and find the next checks.</p>}
    {error && <p role="alert" className="text-xs text-[#F87171]">{error}</p>}
    {activeResult && <div className="space-y-3 text-xs text-[#CBD5E1]" aria-live="polite">
      <p>{activeResult.source === 'live' ? 'Checks ranked by live AI' : 'Checks ranked by rules'} · {activeResult.groups.length} of {activeResult.group_count} groups</p>
      {activeResult.groups.length === 0 && <p>No supported pending findings in this view.</p>}
      {activeResult.groups.map(group => <article key={`${group.rule}:${group.entity_table}`}
        className="rounded border border-[#243554] p-3 space-y-1.5">
        <h3 className="font-semibold text-[#F1F5F9]">{group.rule} · {group.count} pending · {group.entity_table.replace(/_/g, ' ')}</h3>
        {group.source_fields.length > 0 && <p className="break-words">Shared source mappings: {group.source_fields.join(', ')}</p>}
        {group.missing_line_count > 0 && <p>{group.missing_line_count} orders have no line items in the finding evidence.</p>}
        {!!group.repeated_variance_count && <p>{group.repeated_variance_count} findings share the same absolute variance.</p>}
        <ol className="list-decimal pl-5">{group.checks.map(check => <li key={check}>{check}</li>)}</ol>
        <div className="flex flex-wrap gap-x-3 gap-y-1">
          {group.review_ids.map(id => {
            const item = byId.get(id);
            return item && <button key={id} type="button" className="text-[#5EEAD4] underline"
              onClick={() => onOpen(item)}>Review {item.record_ref}</button>;
          })}
        </div>
      </article>)}
    </div>}
  </section>;
}
