import { useRef, useState } from 'react';
import { BarChart3, CheckCircle2, CircleAlert, LoaderCircle } from 'lucide-react';
import { evaluationApi } from '../api/client';
import { EvaluationMetric, EvaluationResult } from '../api/types';

const metrics: { key: EvaluationMetric; label: string }[] = [
  { key: 'precision', label: 'Validator precision' },
  { key: 'recall', label: 'Validator recall' },
  { key: 'dedup_f1', label: 'Duplicate matching F1' },
];
const modes = { cached: 'Legacy fixture lookup', fuzzy: 'Fuzzy baseline', recorded: 'Recorded provider responses', fallback: 'Fallback mappings', mixed: 'Live and fallback mappings', live: 'Live provider mappings' };

const percentage = (value: number) => new Intl.NumberFormat('en', {
  style: 'percent',
  maximumFractionDigits: 2,
}).format(value);

export function EvaluationModal({ migrationId }: { migrationId: string | null }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const request = useRef(0);
  const [result, setResult] = useState<EvaluationResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function open() {
    dialog.current?.showModal();
    const generation = ++request.current;
    setError('');
    setResult(null);
    if (!migrationId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const evaluation = await evaluationApi.get(migrationId);
      if (generation === request.current) setResult(evaluation);
    } catch (reason) {
      if (generation === request.current) {
        setError(reason instanceof Error ? reason.message : 'Evaluation unavailable.');
      }
    } finally {
      if (generation === request.current) setLoading(false);
    }
  }

  return (
    <>
      <button onClick={open} className="flex w-full items-center gap-2 rounded px-2 py-2 text-left text-xs text-[#94A3B8] hover:bg-[#192744] hover:text-[#F1F5F9]">
        <BarChart3 className="size-4 text-[#14B8A6]" /> Evaluation Metrics
      </button>
      <dialog ref={dialog} aria-labelledby="evaluation-heading"
        className="m-auto max-h-[85vh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto rounded-xl border border-[#243554] bg-[#111C33] p-5 text-[#F1F5F9] backdrop:bg-black/70">
        <header className="mb-4 flex items-start justify-between gap-4">
          <div>
            <h2 id="evaluation-heading" className="text-lg font-semibold">Evaluation Metrics</h2>
            {result && <p className="mt-1 text-xs text-[#94A3B8]">
              Synthetic seed {result.dataset.seed} · {result.dataset.total_records} rows · {modes[result.mapping_mode]}
            </p>}
          </div>
          <button onClick={() => dialog.current?.close()}
            className="rounded border border-[#243554] px-3 py-1 text-xs text-[#F1F5F9] hover:border-[#14B8A6]">Close</button>
        </header>

        {!migrationId && <p className="text-sm text-[#94A3B8]">Load the synthetic bundle to evaluate against its ground truth.</p>}
        {loading && <p role="status" className="flex items-center gap-2 text-sm text-[#94A3B8]">
          <LoaderCircle className="size-4 animate-spin" /> Computing evaluation metrics…
        </p>}
        {error && <p role="status" className="flex items-center gap-2 text-sm text-[#FBBF24]">
          <CircleAlert className="size-4 shrink-0" /> {error}
        </p>}

        {result && (
          <div className="space-y-4">
            {['live', 'recorded'].includes(result.mapping_mode) ? (
              <p className="text-sm">Field mapping accuracy {percentage(result.mapping_accuracy)}</p>
            ) : (
              <p className="text-sm text-[#94A3B8]">Offline mapping score {percentage(result.mapping_accuracy)} · excluded from the live and recorded benchmark</p>
            )}
            <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
              {metrics.map(({ key, label }) => {
                const met = result.meets_targets[key];
                const Icon = met ? CheckCircle2 : CircleAlert;
                return (
                  <div key={key} className="rounded-lg border border-[#243554] bg-[#192744] p-3">
                    <h3 className="text-xs font-medium text-[#94A3B8]">{label}</h3>
                    <p className="mt-1 font-mono text-xl font-semibold">{percentage(result[key])}</p>
                    <p className={`mt-2 flex items-center gap-1 text-[11px] ${met ? 'text-[#4ADE80]' : 'text-[#FBBF24]'}`}>
                      <Icon className="size-3.5 shrink-0" /> {met ? 'Meets' : 'Below'} {percentage(result.targets[key])} target
                    </p>
                  </div>
                );
              })}
            </div>

            <dl className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
              <div>
                <dt className="font-semibold">Mapping outcomes</dt>
                <dd className="mt-1 text-[#94A3B8]">
                  {result.mapping.correct_fields} of {result.mapping.expected_fields} expected fields correct · {result.mapping.unexpected_fields} unexpected
                </dd>
              </div>
              <div>
                <dt className="font-semibold">Proposed duplicate pairs</dt>
                <dd className="mt-1 text-[#94A3B8]">
                  {result.deduplication.true_positives} matched · {result.deduplication.false_positives} extra · {result.deduplication.false_negatives} missed
                </dd>
              </div>
              <div>
                <dt className="font-semibold">Valid VINs with check digit X</dt>
                <dd className="mt-1 text-[#94A3B8]">
                  {result.fault_detection.check_digit_x_controls.passed} of {result.fault_detection.check_digit_x_controls.total} passed
                </dd>
              </div>
              <div>
                <dt className="font-semibold">Distinct-customer controls</dt>
                <dd className="mt-1 text-[#94A3B8]">
                  {result.deduplication.same_surname_phone_controls.passed} of {result.deduplication.same_surname_phone_controls.total} kept separate
                </dd>
              </div>
            </dl>
            {result.mapping.mismatches.length > 0 && (
              <details className="rounded border border-[#243554] p-3 text-xs">
                <summary className="cursor-pointer">Mapping mismatches</summary>
                <ul className="mt-2 space-y-1 font-mono text-[#FBBF24]">
                  {result.mapping.mismatches.map(({ legacy_table, legacy_column }) => (
                    <li key={`${legacy_table}.${legacy_column}`}>{legacy_table}.{legacy_column}</li>
                  ))}
                </ul>
              </details>
            )}

            <div className="overflow-x-auto rounded border border-[#243554]">
              <table className="w-full text-left text-xs">
                <caption className="p-3 text-left font-semibold">Fault detection by rule</caption>
                <thead className="bg-[#192744] text-[#94A3B8]">
                  <tr>
                    {['Rule', 'Matched', 'Extra', 'Missed'].map((item) => <th scope="col" className="px-3 py-2" key={item}>{item}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {result.fault_detection.by_rule.map((rule) => (
                    <tr key={rule.rule_id} className="border-t border-[#243554] font-mono">
                      <th scope="row" className="px-3 py-2 text-left font-normal">{rule.rule_id}</th>
                      <td className="px-3 py-2">{rule.true_positives}</td>
                      <td className="px-3 py-2">{rule.false_positives}</td>
                      <td className="px-3 py-2">{rule.false_negatives}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </dialog>
    </>
  );
}
