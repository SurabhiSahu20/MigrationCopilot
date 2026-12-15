import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { QuarantineDrawer } from '../QuarantineDrawer';
import { mappingApi } from '../../api/client';
import type { QuarantinedColumn } from '../../api/types';

vi.mock('../../api/client', () => ({
  mappingApi: {
    suggestQuarantine: vi.fn(),
  },
}));

const sampleColumn: QuarantinedColumn = {
  quarantine_id: 'q-1',
  legacy_table: 'raw_repair_orders',
  legacy_column: 'SHOP_FEE_AMT',
  reason: 'Unrecognized column',
  sample_pattern: '[PATTERN_DECIMAL: $###.##]',
  null_rate: 0.05,
  resolution_status: 'QUARANTINED',
  resolved_target: null,
};

describe('QuarantineDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('shows suggestion card with money warning and fills custom input without submitting', async () => {
    vi.mocked(mappingApi.suggestQuarantine).mockResolvedValue({
      suggested_name: 'shop_fee_amt',
      suggested_type: 'decimal',
      description: 'Legacy column SHOP_FEE_AMT kept as a custom field (decimal, 5% empty).',
      looks_like_money: true,
      confidence: 0.65,
      source: 'deterministic',
    });
    const onResolve = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();

    render(
      <QuarantineDrawer
        isOpen
        onClose={onClose}
        column={sampleColumn}
        migrationId="mig-1"
        onResolve={onResolve}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /suggest with ai/i }));
    expect(await screen.findByText('shop_fee_amt')).toBeInTheDocument();
    expect(screen.getByText('Rule-based suggestion')).toBeInTheDocument();
    expect(screen.getByText(/This looks like a money field/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /use this name/i }));
    expect(screen.getByLabelText(/map to a custom column/i)).toHaveValue('shop_fee_amt');
    expect(onResolve).not.toHaveBeenCalled();
    expect(mappingApi.suggestQuarantine).toHaveBeenCalledWith('mig-1', 'q-1');
  });
});
