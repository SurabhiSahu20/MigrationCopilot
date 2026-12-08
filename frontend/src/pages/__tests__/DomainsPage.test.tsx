import '@testing-library/jest-dom/vitest';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { DomainsOverviewResponse, DomainStatusCard, RoleType } from '../../api/types';
import { DomainsPage } from '../DomainsPage';

const mockUseAuth = vi.fn();
const mockRefreshStatus = vi.fn();
const mockListDomains = vi.fn();
const mockSignoffDomain = vi.fn();

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock('../../components/Layout', () => ({
  useMigration: () => ({
    migrationId: 'MIG-TEST-1',
    refreshStatus: mockRefreshStatus,
  }),
}));

vi.mock('../../api/client', () => ({
  domainsApi: {
    list: (migrationId: string) => mockListDomains(migrationId),
    signoff: (migrationId: string, domain: string) => mockSignoffDomain(migrationId, domain),
  },
}));

function makeCard(overrides: Partial<DomainStatusCard>): DomainStatusCard {
  return {
    name: 'core',
    display_name: 'Core Master Data',
    depth: 'snapshot',
    depends_on: [],
    active: true,
    signoff_roles: ['controller', 'admin'],
    can_user_sign: true,
    has_money_fields: true,
    rows_loaded: 120,
    record_counts: {
      sources: { raw_customers_sales: 120 },
      targets: { customers_unified: 100 },
      total_source_rows: 120,
      total_target_rows: 100,
    },
    findings_by_tier: { tier1: 95, tier2: 3, tier3: 0, info: 0, total: 3 },
    pending_tier3: 0,
    control_totals: [
      {
        field: 'customer_deposit',
        legacy_total: '500.00',
        verified_total: '500.00',
        approved_adjustments: '0.00',
        explicitly_excluded_dollars: '0.00',
        unexplained_dollars: '0.00',
        unexplained_absolute: '0.00',
      },
    ],
    unexplained_dollars: '0.00',
    blockers: [],
    can_sign: true,
    signed: false,
    signoff: null,
    ...overrides,
  };
}

function makeOverview(role: RoleType, coreSigned = false): DomainsOverviewResponse {
  const canMoneySign = role === 'controller' || role === 'admin';
  const canNonMoneySign = role !== 'viewer';
  return {
    migration_id: 'MIG-TEST-1',
    domains: [
      makeCard({
        name: 'core',
        display_name: 'Core Master Data',
        can_user_sign: canMoneySign,
        has_money_fields: true,
        signed: coreSigned,
        signoff: coreSigned
          ? {
              domain: 'core',
              signed_by_user: 'sarah_controller',
              signed_by_role: 'controller',
              domain_manifest_sha256: 'abc123def4567890',
              signed_at_utc: '2026-12-08T01:00:00+00:00',
            }
          : null,
      }),
      makeCard({
        name: 'inventory',
        display_name: 'Vehicle Inventory',
        depends_on: ['core'],
        rows_loaded: 140,
        record_counts: {
          sources: { raw_inventory: 140 },
          targets: { inventory_units: 140 },
          total_source_rows: 140,
          total_target_rows: 140,
        },
        can_user_sign: canMoneySign,
        has_money_fields: true,
      }),
      makeCard({
        name: 'service',
        display_name: 'Service Operations',
        depth: 'history',
        depends_on: ['core'],
        rows_loaded: 200,
        record_counts: {
          sources: { raw_repair_orders: 200 },
          targets: { repair_orders: 200 },
          total_source_rows: 200,
          total_target_rows: 200,
        },
        signoff_roles: ['controller', 'admin', 'specialist'],
        can_user_sign: canNonMoneySign,
        has_money_fields: false,
      }),
      makeCard({
        name: 'accounting',
        display_name: 'Accounting & General Ledger',
        depth: 'history',
        signoff_roles: ['controller', 'admin'],
        can_user_sign: canMoneySign,
        has_money_fields: true,
        rows_loaded: 85,
        record_counts: {
          sources: { raw_gl_journals: 85 },
          targets: { gl_journals: 30, gl_journal_lines: 85 },
          total_source_rows: 85,
          total_target_rows: 115,
        },
        findings_by_tier: { tier1: 28, tier2: 0, tier3: 2, info: 0, total: 2 },
        pending_tier3: 2,
        unexplained_dollars: '125.00',
        can_sign: false,
      }),
    ],
    cross_domain: {
      findings_by_tier: { tier2: 1, tier3: 2, info: 0 },
      findings_count: 3,
      skipped_count: 0,
      pending_tier3: 2,
      can_release: false,
    },
    all_active_domains_signed: false,
  };
}

function renderPage(): React.ReactElement {
  return (
    <MemoryRouter>
      <DomainsPage />
    </MemoryRouter>
  );
}

describe('DomainsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRefreshStatus.mockResolvedValue(undefined);
  });

  afterEach(() => {
    cleanup();
  });

  it('renders all 4 pack cards, tier counts, unexplained status, and cross-domain card', async () => {
    mockUseAuth.mockReturnValue({ user: { role: 'controller', display_name: 'Sarah', username: 'sarah' } });
    mockListDomains.mockResolvedValue(makeOverview('controller'));

    render(renderPage());

    expect(await screen.findByText('Core Master Data')).toBeInTheDocument();
    expect(screen.getByText('Vehicle Inventory')).toBeInTheDocument();
    expect(screen.getByText('Service Operations')).toBeInTheDocument();
    expect(screen.getByText('Accounting & General Ledger')).toBeInTheDocument();

    const coreCard = screen.getByText('Core Master Data').closest('article')!;
    expect(within(coreCard).getByText('120')).toBeInTheDocument();
    expect(coreCard.querySelector('[data-unexplained-status="clean"]')).toBeInTheDocument();

    const accountingCard = screen.getByText('Accounting & General Ledger').closest('article')!;
    expect(within(accountingCard).getByText('$125.00')).toBeInTheDocument();
    expect(accountingCard.querySelector('[data-unexplained-status="variance"]')).toBeInTheDocument();

    const xdLink = screen.getByRole('link', { name: /view cross-domain findings/i });
    expect(xdLink).toHaveAttribute('href', '/validation?domain=cross_domain');
  });

  it('gates sign-off buttons by allowed pack roles and explains money-domain restriction', async () => {
    mockUseAuth.mockReturnValue({ user: { role: 'specialist', display_name: 'Alex', username: 'alex' } });
    mockListDomains.mockResolvedValue(makeOverview('specialist'));

    render(renderPage());

    expect(await screen.findByRole('button', { name: /sign off service operations/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /sign off core master data/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /sign off accounting & general ledger/i })).not.toBeInTheDocument();
    expect(screen.getAllByText(/contains protected money fields/i).length).toBeGreaterThanOrEqual(3);

    cleanup();
    mockUseAuth.mockReturnValue({ user: { role: 'viewer', display_name: 'Dave', username: 'dave' } });
    mockListDomains.mockResolvedValue(makeOverview('viewer'));

    render(renderPage());
    expect(await screen.findByText('Core Master Data')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /sign off/i })).not.toBeInTheDocument();
  });

  it('signs off a money domain as controller when allowed and reloads state', async () => {
    mockUseAuth.mockReturnValue({ user: { role: 'controller', display_name: 'Sarah', username: 'sarah' } });
    mockListDomains
      .mockResolvedValueOnce(makeOverview('controller', false))
      .mockResolvedValueOnce(makeOverview('controller', true));
    mockSignoffDomain.mockResolvedValue({
      migration_id: 'MIG-TEST-1',
      domain: 'core',
      display_name: 'Core Master Data',
      signed_by_user: 'sarah_controller',
      signed_by_role: 'controller',
      domain_manifest_sha256: 'abc123def4567890',
      signed_at_utc: '2026-12-08T01:00:00+00:00',
      superseded: false,
    });

    render(renderPage());

    const signButton = await screen.findByRole('button', { name: /sign off core master data/i });
    fireEvent.click(signButton);

    await waitFor(() => {
      expect(mockSignoffDomain).toHaveBeenCalledWith('MIG-TEST-1', 'core');
    });
    expect(await screen.findByText(/signed by sarah_controller \(controller\)/i)).toBeInTheDocument();
    expect(mockRefreshStatus).toHaveBeenCalled();
  });
});
