import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { DiffCard } from '../DiffCard';
import { reviewApi } from '../../api/client';
import type { ReviewItem } from '../../api/types';

vi.mock('../../api/client', () => ({
  reviewApi: {
    assist: vi.fn(),
    preview: vi.fn(),
    draftNote: vi.fn(),
  },
}));

const sampleItem: ReviewItem = {
  review_id: 'rev-1',
  migration_id: 'mig-1',
  tier: 3,
  item_type: 'FINANCIAL_DISCREPANCY',
  domain: 'service',
  related_domains: ['service'],
  entity_table: 'repair_orders',
  record_ref: 'RO-100',
  rule_id: 'RULE_RO_003',
  touches_money: true,
  legacy_payload: { ro_total: '125.00' },
  proposed_payload: {
    ro_total: '120.00',
    line_items: [{ line_num: 1, op_code: 'OIL', labor: '80.00', parts: '40.00', total: '120.00' }],
  },
  dollar_delta: '5.00',
  status: 'PENDING',
  reviewer_id: null,
  reviewer_role: null,
  decision: null,
  decision_note: null,
  decided_at: null,
};

describe('DiffCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('requires choosing a decision before drafting, keeps note editable, and asks inline before replacing', async () => {
    vi.mocked(reviewApi.draftNote)
      .mockResolvedValueOnce({
        note: 'Accepted the calculated RO total of 120.00; the source header showed 125.00.',
        source: 'deterministic',
        numbers_grounded: true,
      })
      .mockResolvedValueOnce({
        note: 'Excluded this record from the migration export after reviewing the validation finding.',
        source: 'live',
        numbers_grounded: true,
      });

    const onDecide = vi.fn().mockResolvedValue(undefined);
    render(
      <DiffCard
        item={sampleItem}
        userRole="controller"
        onDecide={onDecide}
        isFocused={false}
      />
    );

    const draftButton = screen.getByRole('button', { name: /draft note/i });
    expect(draftButton).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: /^approve$/i }));
    expect(draftButton).toBeEnabled();

    fireEvent.click(draftButton);
    const textarea = screen.getByLabelText('Decision note') as HTMLTextAreaElement;
    expect(await screen.findByText('Template draft — edit before submitting')).toBeInTheDocument();
    expect(textarea.value).toContain('120.00');

    fireEvent.change(textarea, { target: { value: `${textarea.value} Verified.` } });
    expect(textarea.value).toContain('Verified.');

    fireEvent.click(screen.getByRole('button', { name: /^reject$/i }));
    fireEvent.click(draftButton);
    expect(screen.getByText('Replace your note?')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^replace$/i }));
    expect(await screen.findByText('AI draft — edit before submitting')).toBeInTheDocument();
    expect(textarea.value).toContain('Excluded this record');
    expect(onDecide).not.toHaveBeenCalled();
  });
});
