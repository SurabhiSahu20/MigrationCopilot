import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { ReconciliationSummary } from '../api/types';

export function formatDollars(amount: string) {
  const negative = amount.startsWith('-');
  const [whole, cents] = amount.replace(/^-/, '').split('.');
  return `${negative ? '-' : ''}$${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${(cents ?? '').padEnd(2, '0')}`;
}

const labels: Record<string, string> = {
  ro_total: 'Repair order totals',
  ro_line_total: 'Repair order line totals',
  gl_debits: 'GL debits',
  gl_credits: 'GL credits',
  customer_deposit: 'Customer deposits',
  balance_due: 'Balances due',
};

export function ControlTotalsTable({ summary }: { summary: ReconciliationSummary }) {
  const balanced = summary.unexplained_dollars === '0.00';
  const icon = balanced ? <CheckCircle2 className="size-4" /> : <AlertTriangle className="size-4" />;

  return (
    <section aria-labelledby="control-totals-heading" className="overflow-x-auto rounded-lg border border-[#243554] bg-[#111C33]">
      <h2 id="control-totals-heading" className="p-4 text-sm font-semibold">Control totals</h2>
      <table className="w-full text-left text-xs">
        <thead className="bg-[#192744] text-[#94A3B8]">
          <tr>
            <th scope="col" className="px-4 py-2.5">Protected field</th>
            {['Legacy source', 'Verified output', 'Approved adjustments', 'Explicit exclusions', 'Unexplained variance'].map((label) => (
              <th key={label} scope="col" className="px-4 py-2.5 text-right">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {summary.control_totals.map((row) => (
            <tr key={row.field} className="border-t border-[#243554]">
              <th scope="row" className="px-4 py-2.5 font-medium">{labels[row.field] ?? row.field}</th>
              {[row.legacy_total, row.verified_total, row.approved_adjustments, row.explicitly_excluded_dollars].map((amount, index) => (
                <td key={index} className="px-4 py-2.5 text-right font-mono">{formatDollars(amount)}</td>
              ))}
              <td className={`px-4 py-2.5 text-right font-mono ${row.unexplained_absolute === '0.00' ? 'text-[#4ADE80]' : 'text-[#F87171]'}`}>
                {formatDollars(row.unexplained_dollars)}
                {row.unexplained_dollars === '0.00' && row.unexplained_absolute !== '0.00' && (
                  <div>Offsets: {formatDollars(row.unexplained_absolute)}</div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot className="border-t border-[#243554] bg-[#192744] text-sm">
          <tr>
            <th scope="row" colSpan={5} className="px-4 py-3">Total unexplained dollars</th>
            <td className={`px-4 py-3 font-mono font-semibold ${balanced ? 'text-[#4ADE80]' : 'text-[#F87171]'}`}>
              <span className="flex items-center justify-end gap-2">{icon}{formatDollars(summary.unexplained_dollars)}</span>
            </td>
          </tr>
        </tfoot>
      </table>
    </section>
  );
}
