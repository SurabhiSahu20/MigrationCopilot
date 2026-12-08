import '@testing-library/jest-dom/vitest';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import {
  DomainClassificationResponse,
  DomainsOverviewResponse,
  DomainStatusCard,
  RoleType,
} from '../../api/types';
import { DomainsPage } from '../DomainsPage';

const mockUseAuth = vi.fn();
const mockRefreshStatus = vi.fn();
const mockListDomains = vi.fn();
const mockGetClassification = vi.fn();
const mockReassignClassification = vi.fn();
const mockConfirmDomains = vi.fn();
const mockUnconfirmDomains = vi.fn();
const mockSignoffDomain = vi.fn();
const mockNavigate = vi.fn();

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock('../../components/Layout', () => ({
  useMigration: () => ({
    migrationId: 'MIG-TEST-1',
    domainsConfirmed: true,
    activeDomains: ['core', 'service', 'accounting', 'inventory'],
    refreshStatus: mockRefreshStatus,
  }),
}));

vi.mock('../../api/client', () => ({
  domainsApi: {
    list: (migrationId: string) => mockListDomains(migrationId),
    getClassification: (migrationId: string) => mockGetClassification(migrationId),
    reassignClassification: (migrationId: string, cid: string, rawTable: string, reason?: string) =>
      mockReassignClassification(migrationId, cid, rawTable, reason),
    confirm: (migrationId: string) => mockConfirmDomains(migrationId),
    unconfirm: (migrationId: string) => mockUnconfirmDomains(migrationId),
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

function makeClassification(overrides: Partial<DomainClassificationResponse> = {}): DomainClassificationResponse {
  return {
    migration_id: 'MIG-TEST-1',
    domains_confirmed: true,
    active_domains: ['accounting'],
    domains_confirmed_by: 'sarah_controller',
    domains_confirmed_at: '2026-12-08T01:00:00+00:00',
    can_confirm: true,
    unassigned_count: 0,
    collision_count: 0,
    files: [
      {
        classification_id: 'cls_gl',
        migration_id: 'MIG-TEST-1',
        file_name: 'gl_export.csv',
        staging_table: 'raw_gl_journals',
        detected_raw_table: 'raw_gl_journals',
        detected_domain: 'accounting',
        score: 0.92,
        verdict: 'DETECTED',
        candidates: [
          {
            raw_table: 'raw_gl_journals',
            domain: 'accounting',
            score: 0.92,
            matched_id_headers: ['JRNL_ID'],
            matched_required: ['DR_AMT', 'CR_AMT'],
            matched_alias_headers: ['ACCT_NO'],
            missing_required: [],
          },
        ],
        suggested_raw_table: 'raw_gl_journals',
        missing_required: [],
        collision: false,
        assigned_raw_table: 'raw_gl_journals',
        method: 'header_vocab',
        row_count: 85,
      },
    ],
    excluded_files: [],
    available_targets: [
      { raw_table: 'raw_customers_sales', domain: 'core', display_name: 'Core Master Data', target_table: 'customers_unified' },
      { raw_table: 'raw_gl_journals', domain: 'accounting', display_name: 'Accounting & General Ledger', target_table: 'gl_journal_lines' },
    ],
    rule_plan: {
      active_domains: ['accounting'],
      domains: [
        {
          domain: 'core',
          display_name: 'Core Master Data',
          active: false,
          reason: 'not_present',
          assigned_tables: [],
          rule_ids: [],
          skipped_rule_ids: ['RULE_VIN_001'],
          control_totals: [],
          signoff_roles: ['controller', 'admin'],
          requires_money_approval: true,
        },
        {
          domain: 'accounting',
          display_name: 'Accounting & General Ledger',
          active: true,
          reason: 'source_assigned',
          assigned_tables: ['raw_gl_journals'],
          rule_ids: ['RULE_GL_004', 'RULE_TYPE_006'],
          skipped_rule_ids: [],
          control_totals: ['gl_debits', 'gl_credits'],
          signoff_roles: ['controller', 'admin'],
          requires_money_approval: true,
        },
      ],
      cross_domain_rules: [
        { rule_id: 'XD_001', related_domains: ['inventory', 'core'], will_run: false, reason: 'inactive_domains: inventory, core' },
      ],
      warnings: [],
      total_active_rules: 2,
      total_active_cross_domain_rules: 0,
    },
    ...overrides,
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
    mockGetClassification.mockResolvedValue(makeClassification());
  });

  afterEach(() => {
    cleanup();
  });

  it('renders all 4 pack cards, tier counts, unexplained status, and cross-domain card', async () => {
    mockUseAuth.mockReturnValue({ user: { role: 'controller', display_name: 'Sarah', username: 'sarah' } });
    mockListDomains.mockResolvedValue(makeOverview('controller'));

    render(renderPage());

    expect(await screen.findByRole('heading', { name: 'Core Master Data' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Vehicle Inventory' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Service Operations' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Accounting & General Ledger' })).toBeInTheDocument();

    const coreCard = screen.getByRole('heading', { name: 'Core Master Data' }).closest('article')!;
    expect(within(coreCard).getByText('120')).toBeInTheDocument();
    expect(coreCard.querySelector('[data-unexplained-status="clean"]')).toBeInTheDocument();

    const accountingCard = screen.getByRole('heading', { name: 'Accounting & General Ledger' }).closest('article')!;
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
    expect(await screen.findByRole('heading', { name: 'Core Master Data' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /sign off/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /confirm domains/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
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

  it('handles ambiguous suggestions, exclusions, confirm warnings, and unconfirm', async () => {
    mockUseAuth.mockReturnValue({ user: { role: 'controller', display_name: 'Sarah', username: 'sarah' } });
    mockListDomains.mockResolvedValue(makeOverview('controller'));

    const initial = makeClassification({
      domains_confirmed: false,
      active_domains: [],
      domains_confirmed_by: null,
      domains_confirmed_at: null,
      can_confirm: false,
      unassigned_count: 2,
      files: [
        {
          classification_id: 'cls_cust',
          migration_id: 'MIG-TEST-1',
          file_name: 'cust_export.csv',
          staging_table: 'raw_unassigned_1',
          detected_raw_table: 'raw_customers_sales',
          detected_domain: 'core',
          score: 0.72,
          verdict: 'AMBIGUOUS',
          candidates: [
            {
              raw_table: 'raw_customers_sales',
              domain: 'core',
              score: 0.72,
              matched_id_headers: ['CUSTNO'],
              matched_required: ['FIRST_NAME'],
              matched_alias_headers: [],
              missing_required: [],
            },
            {
              raw_table: 'raw_customers_service',
              domain: 'core',
              score: 0.72,
              matched_id_headers: ['CUSTNO'],
              matched_required: ['FIRST_NAME'],
              matched_alias_headers: [],
              missing_required: [],
            },
          ],
          suggested_raw_table: 'raw_customers_sales',
          missing_required: ['CREDIT'],
          collision: false,
          assigned_raw_table: null,
          method: 'header_vocab',
          row_count: 50,
        },
        {
          classification_id: 'cls_notes',
          migration_id: 'MIG-TEST-1',
          file_name: 'notes_dump.csv',
          staging_table: 'raw_unassigned_2',
          detected_raw_table: null,
          detected_domain: null,
          score: null,
          verdict: 'UNRECOGNIZED',
          candidates: [],
          suggested_raw_table: null,
          missing_required: [],
          collision: false,
          assigned_raw_table: null,
          method: 'header_vocab',
          row_count: 10,
        },
      ],
    });

    const afterSuggestion = makeClassification({
      domains_confirmed: false,
      active_domains: [],
      can_confirm: false,
      unassigned_count: 1,
      files: [
        {
          ...initial.files[0],
          staging_table: 'raw_customers_sales',
          assigned_raw_table: 'raw_customers_sales',
          method: 'human_override',
        },
        initial.files[1],
      ],
    });

    const afterExclude = makeClassification({
      domains_confirmed: false,
      active_domains: [],
      can_confirm: true,
      unassigned_count: 0,
      files: [afterSuggestion.files[0]],
      excluded_files: [
        {
          classification_id: 'cls_notes',
          file_name: 'notes_dump.csv',
          row_count: 10,
          exclude_reason: 'Human excluded',
        },
      ],
    });

    const confirmedState = makeClassification({
      domains_confirmed: true,
      active_domains: ['core'],
      files: [afterSuggestion.files[0]],
      excluded_files: afterExclude.excluded_files,
    });

    mockGetClassification
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce(confirmedState)
      .mockResolvedValueOnce(afterExclude);
    mockReassignClassification
      .mockResolvedValueOnce(afterSuggestion)
      .mockResolvedValueOnce(afterExclude);
    mockConfirmDomains.mockResolvedValue({
      migration_id: 'MIG-TEST-1',
      domains_confirmed: true,
      active_domains: ['core'],
      domains_confirmed_by: 'sarah_controller',
      domains_confirmed_at: '2026-12-08T01:05:00+00:00',
      warnings: ["File 'gl_no_credit.csv' is missing required column (CREDIT): RULE_GL_004 will flag every journal as unbalanced."],
      rule_plan: confirmedState.rule_plan,
    });
    mockUnconfirmDomains.mockResolvedValue(afterExclude);

    render(renderPage());

    expect(await screen.findByText('cust_export.csv')).toBeInTheDocument();
    expect(screen.getByText('AMBIGUOUS')).toBeInTheDocument();
    expect(screen.getByText('UNRECOGNIZED')).toBeInTheDocument();
    expect(screen.getByText(/missing required: credit/i)).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: /confirm domains & unlock pipeline/i });
    expect(confirmBtn).toBeDisabled();

    // Accept suggestion pill for ambiguous customer file
    fireEvent.click(screen.getByRole('button', { name: /accept suggestion: raw_customers_sales/i }));
    await waitFor(() => {
      expect(mockReassignClassification).toHaveBeenCalledWith('MIG-TEST-1', 'cls_cust', 'raw_customers_sales', undefined);
    });

    // Exclude unrecognized notes file via dropdown
    const notesSelect = screen.getByLabelText('Assign table for notes_dump.csv');
    fireEvent.change(notesSelect, { target: { value: 'exclude' } });
    await waitFor(() => {
      expect(mockReassignClassification).toHaveBeenCalledWith('MIG-TEST-1', 'cls_notes', 'exclude', undefined);
    });

    expect(await screen.findByText(/excluded source files/i)).toBeInTheDocument();
    const readyConfirm = screen.getByRole('button', { name: /confirm domains & unlock pipeline/i });
    expect(readyConfirm).toBeEnabled();

    fireEvent.click(readyConfirm);
    await waitFor(() => {
      expect(mockConfirmDomains).toHaveBeenCalledWith('MIG-TEST-1');
    });
    expect(await screen.findByText(/RULE_GL_004 will flag every journal/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /proceed to step 3: profile & mask/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /unlock & edit domains/i }));
    await waitFor(() => {
      expect(mockUnconfirmDomains).toHaveBeenCalledWith('MIG-TEST-1');
    });
  });
});
