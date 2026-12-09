import '@testing-library/jest-dom/vitest';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { UploadPage } from '../UploadPage';

const mockNavigate = vi.fn();
const mockSetActiveMigration = vi.fn();
const mockLoadSynthetic = vi.fn();
const mockUploadFiles = vi.fn();
const mockListOwnWorkspaces = vi.fn();

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('../../components/Layout', () => ({
  useMigration: () => ({
    migrationId: null,
    domainsConfirmed: false,
    activeDomains: [],
    setActiveMigration: mockSetActiveMigration,
  }),
}));

vi.mock('../../api/client', () => ({
  uploadApi: {
    loadSynthetic: () => mockLoadSynthetic(),
    listOwnWorkspaces: () => mockListOwnWorkspaces(),
    uploadFiles: (fd: FormData, mid?: string) => mockUploadFiles(fd, mid),
  },
}));

describe('UploadPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('lets users resume their own workspace after an upload reaches the quota', async () => {
    mockLoadSynthetic.mockRejectedValue(Object.assign(new Error('Workspace quota reached'), { status: 429 }));
    mockListOwnWorkspaces.mockResolvedValue(['MIG-EXISTING']);

    render(<MemoryRouter><UploadPage /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: /load synthetic legacy dms bundle/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Workspace quota reached');

    fireEvent.click(screen.getByRole('button', { name: /find my workspaces/i }));
    fireEvent.click(await screen.findByRole('button', { name: 'Resume MIG-EXISTING' }));
    expect(mockSetActiveMigration).toHaveBeenCalledWith('MIG-EXISTING');
    expect(mockNavigate).toHaveBeenCalledWith('/domains');
    expect(mockLoadSynthetic).toHaveBeenCalledTimes(1);
  });

  it('shows detection verdicts after ingest and directs user to Domains without profiling bypass', async () => {
    mockLoadSynthetic.mockResolvedValue({
      migration_id: 'MIG-UP-1',
      tables: [
        { table_name: 'raw_gl_journals', row_count: 42, columns: ['JRNL_ID', 'DR_AMT', 'CR_AMT'] },
        { table_name: 'raw_unassigned_1', row_count: 15, columns: ['CUSTNO', 'FIRST_NAME'] },
      ],
      warnings: [],
      classifications: [
        {
          classification_id: 'cls_1',
          migration_id: 'MIG-UP-1',
          file_name: 'gl.csv',
          staging_table: 'raw_gl_journals',
          verdict: 'DETECTED',
          candidates: [],
          missing_required: [],
          collision: false,
          assigned_raw_table: 'raw_gl_journals',
          method: 'header_vocab',
          row_count: 42,
        },
        {
          classification_id: 'cls_2',
          migration_id: 'MIG-UP-1',
          file_name: 'cust.csv',
          staging_table: 'raw_unassigned_1',
          verdict: 'AMBIGUOUS',
          candidates: [],
          missing_required: [],
          collision: true,
          assigned_raw_table: null,
          method: 'header_vocab',
          row_count: 15,
        },
      ],
    });

    render(
      <MemoryRouter>
        <UploadPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /load synthetic legacy dms bundle/i }));

    expect(await screen.findByText('raw_gl_journals')).toBeInTheDocument();
    expect(screen.getByText('DETECTED')).toBeInTheDocument();
    expect(screen.getByText('AMBIGUOUS')).toBeInTheDocument();
    expect(screen.getByText('COLLISION')).toBeInTheDocument();

    expect(screen.queryByRole('button', { name: /profile & mask/i })).not.toBeInTheDocument();
    const nextBtn = screen.getByRole('button', { name: /proceed to step 2: review & confirm domains/i });
    fireEvent.click(nextBtn);
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/domains');
    });
  });
});
