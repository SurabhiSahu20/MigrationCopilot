import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { reviewApi } from '../api/client';
import type { ReviewItem } from '../api/types';
import { ExceptionInvestigator } from './ExceptionInvestigator';

vi.mock('../api/client', () => ({ reviewApi: { investigate: vi.fn() } }));

describe('ExceptionInvestigator', () => {
  it('shows the source evidence and opens a finding from its group', async () => {
    vi.mocked(reviewApi.investigate).mockResolvedValue({
      source: 'deterministic',
      group_count: 1,
      groups: [{
        rule: 'RULE_RO_003', entity_table: 'repair_orders', count: 2,
        review_ids: ['review-1'], source_fields: ['raw_repair_orders.RO_TOTAL (parse decimal)'],
        missing_line_count: 1, repeated_variance_count: 2,
        checks: ['Check whether the source export omitted repair order lines.'],
      }],
    });
    const item = { review_id: 'review-1', record_ref: 'RO-1' } as ReviewItem;
    const open = vi.fn();
    render(<ExceptionInvestigator migrationId="test-migration" domain="service" items={[item]} onOpen={open} />);

    fireEvent.click(screen.getByRole('button', { name: 'Investigate pending findings' }));
    expect(await screen.findByText(/Checks ranked by rules/)).toBeTruthy();
    expect(screen.getByText(/raw_repair_orders.RO_TOTAL/)).toBeTruthy();
    expect(screen.getByText(/same absolute variance/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Review RO-1' }));
    expect(reviewApi.investigate).toHaveBeenCalledWith('test-migration', 'service');
    expect(open).toHaveBeenCalledWith(item);
  });
});
