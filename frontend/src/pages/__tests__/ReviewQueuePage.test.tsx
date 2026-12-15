import '@testing-library/jest-dom/vitest';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ReviewQueuePage } from '../ReviewQueuePage';
import { reviewApi } from '../../api/client';
import type { ReviewItem } from '../../api/types';

const mockUseAuth = vi.fn();

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock('../../components/Layout', () => ({
  useMigration: () => ({
    migrationId: 'mig-1',
    refreshStatus: vi.fn().mockResolvedValue(undefined),
    openDemoRoleSwitcher: vi.fn(),
  }),
}));

vi.mock('../../api/client', () => ({
  reviewApi: {
    getQueue: vi.fn(),
    runRouting: vi.fn(),
    investigate: vi.fn(),
    decide: vi.fn(),
    assist: vi.fn(),
    preview: vi.fn(),
    draftNote: vi.fn(),
  },
}));

const items: ReviewItem[] = [
  {
    review_id: 'rev-1',
    migration_id: 'mig-1',
    tier: 3,
    item_type: 'FINANCIAL_DISCREPANCY',
    domain: 'service',
    related_domains: ['service'],
    entity_table: 'repair_orders',
    record_ref: 'RO-SMALL',
    rule_id: 'RULE_RO_003',
    touches_money: true,
    legacy_payload: { ro_total: '20.00' },
    proposed_payload: { ro_total: '15.00', line_items: [{ total: '15.00' }] },
    dollar_delta: '5.00',
    status: 'PENDING',
    reviewer_id: null,
    reviewer_role: null,
    decision: null,
    decision_note: null,
    decided_at: null,
  },
  {
    review_id: 'rev-2',
    migration_id: 'mig-1',
    tier: 3,
    item_type: 'FINANCIAL_DISCREPANCY',
    domain: 'accounting',
    related_domains: ['accounting'],
    entity_table: 'gl_journals',
    record_ref: 'GL-BIG',
    rule_id: 'RULE_GL_004',
    touches_money: true,
    legacy_payload: { debit: '1000.00' },
    proposed_payload: { credit: '800.00' },
    dollar_delta: '-200.00',
    status: 'PENDING',
    reviewer_id: null,
    reviewer_role: null,
    decision: null,
    decision_note: null,
    decided_at: null,
  },
  {
    review_id: 'rev-3',
    migration_id: 'mig-1',
    tier: 3,
    item_type: 'FINANCIAL_DISCREPANCY',
    domain: 'service',
    related_domains: ['service'],
    entity_table: 'repair_orders',
    record_ref: 'RO-MED',
    rule_id: 'RULE_RO_003',
    touches_money: true,
    legacy_payload: { ro_total: '90.00' },
    proposed_payload: { ro_total: '40.00', line_items: [{ total: '40.00' }] },
    dollar_delta: '50.00',
    status: 'PENDING',
    reviewer_id: null,
    reviewer_role: null,
    decision: null,
    decision_note: null,
    decided_at: null,
  },
];

describe('ReviewQueuePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseAuth.mockReturnValue({ user: { user_id: 'u1', username: 'ctrl', display_name: 'Sarah', role: 'controller' } });
    vi.mocked(reviewApi.getQueue).mockResolvedValue({
      migration_id: 'mig-1',
      count: items.length,
      unexplained_dollars: '255.00',
      tier3_pending_count: 3,
      items,
      auto_applied: [],
    });
    vi.mocked(reviewApi.investigate).mockResolvedValue({
      source: 'deterministic',
      group_count: 2,
      groups: [
        {
          rule: 'RULE_RO_003',
          entity_table: 'repair_orders',
          count: 2,
          review_ids: ['rev-1', 'rev-3'],
          source_fields: ['raw_repair_orders.RO_AMT_TOT (parse decimal)'],
          missing_line_count: 0,
          repeated_variance_count: 0,
          checks: ['Compare the mapped order and line totals against the original export.'],
        },
      ],
    });
  });

  afterEach(() => {
    cleanup();
  });

  it('filters by error type with counts, sorts by dollar impact, groups by root cause, and supports J/K focus', async () => {
    const { container } = render(
      <MemoryRouter>
        <ReviewQueuePage />
      </MemoryRouter>
    );

    expect(await screen.findByText('RO-SMALL')).toBeInTheDocument();

    const filterSelect = screen.getByLabelText('Filter by error type');
    expect(filterSelect).toHaveTextContent("RO total doesn't match its lines (2)");
    expect(filterSelect).toHaveTextContent('Unbalanced GL journal (1)');

    fireEvent.change(filterSelect, { target: { value: 'RULE_RO_003' } });
    expect(screen.getByText('RO-SMALL')).toBeInTheDocument();
    expect(screen.getByText('RO-MED')).toBeInTheDocument();
    expect(screen.queryByText('GL-BIG')).not.toBeInTheDocument();

    fireEvent.change(filterSelect, { target: { value: 'all' } });
    fireEvent.change(screen.getByLabelText('Sort review items'), { target: { value: 'dollar_desc' } });

    const orderedCards = Array.from(container.querySelectorAll('[data-review-id]')).map((el) => el.getAttribute('data-review-id'));
    expect(orderedCards).toEqual(['rev-2', 'rev-3', 'rev-1']);

    expect(container.querySelector('[data-review-id="rev-2"]')).toHaveClass('ring-2');
    fireEvent.keyDown(window, { key: 'j' });
    expect(container.querySelector('[data-review-id="rev-3"]')).toHaveClass('ring-2');
    fireEvent.keyDown(window, { key: 'k' });
    expect(container.querySelector('[data-review-id="rev-2"]')).toHaveClass('ring-2');

    fireEvent.click(screen.getByRole('button', { name: 'Grouped by root cause' }));
    expect(await screen.findByText('Rule-based checks')).toBeInTheDocument();
    expect(screen.getAllByText('Compare the mapped order and line totals against the original export.').length).toBeGreaterThanOrEqual(1);
    expect(reviewApi.investigate).toHaveBeenCalledTimes(1);
  });

  it('renders client-side groups for specialists without calling investigate or showing an error', async () => {
    mockUseAuth.mockReturnValue({ user: { user_id: 'u2', username: 'spec', display_name: 'Alex', role: 'specialist' } });

    render(
      <MemoryRouter>
        <ReviewQueuePage />
      </MemoryRouter>
    );

    expect(await screen.findByText('RO-SMALL')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Grouped by root cause' }));
    expect(screen.getByText("RO total doesn't match its lines")).toBeInTheDocument();
    expect(screen.getByText('Unbalanced GL journal')).toBeInTheDocument();
    expect(reviewApi.investigate).not.toHaveBeenCalled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
