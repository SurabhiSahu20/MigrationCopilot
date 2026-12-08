import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Navigate, NavLink, Outlet, useLocation, useNavigate, useOutletContext } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { EvaluationModal } from './EvaluationModal';
import { formatDollars } from './ControlTotalsTable';
import { DomainBadge } from './DomainBadge';
import { migrationApi } from '../api/client';
import { MigrationStatus, RoleType } from '../api/types';
import {
  FileSpreadsheet,
  ShieldCheck,
  Cpu,
  CheckCircle2,
  Users,
  GitPullRequest,
  FileCheck,
  Layers,
  DollarSign,
  LogOut,
  Repeat,
  Shield,
  Circle,
  Lock,
  ShieldAlert
} from 'lucide-react';

interface MigrationContext {
  migrationId: string | null;
  availableStep: number;
  liveAIProvider?: string;
  domainsConfirmed: boolean;
  activeDomains: string[];
  setActiveMigration: (id: string) => void;
  clearActiveMigration: (id: string) => void;
  refreshStatus: () => Promise<void>;
  openDemoRoleSwitcher?: () => void;
}

export const useMigration = () => useOutletContext<MigrationContext>();

export const Layout: React.FC = () => {
  const { user, logout, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [migrationId, setMigrationId] = useState(() => localStorage.getItem('active_migration_id'));
  const [status, setStatus] = useState<MigrationStatus | null>(null);
  const [statusError, setStatusError] = useState(false);
  const [roleError, setRoleError] = useState('');
  const [roleSelection, setRoleSelection] = useState<RoleType>('controller');
  const [rolePassword, setRolePassword] = useState('');
  const [switching, setSwitching] = useState(false);
  const [demoMode, setDemoMode] = useState(false);
  const roleDialog = useRef<HTMLDialogElement>(null);
  const statusRequest = useRef(0);

  const setActiveMigration = (id: string) => {
    localStorage.setItem('active_migration_id', id);
    sessionStorage.removeItem('workspace_expired_notice');
    setStatus(null);
    setStatusError(false);
    setMigrationId(id);
  };

  const clearActiveMigration = (id: string) => {
    localStorage.setItem('last_signed_migration_id', id);
    localStorage.removeItem('active_migration_id');
    setMigrationId(null);
    setStatus(null);
  };

  const handleWorkspaceExpired = useCallback(() => {
    localStorage.removeItem('active_migration_id');
    sessionStorage.setItem('workspace_expired_notice', 'This workspace expired after inactivity. Start a new migration.');
    setStatus(null);
    setStatusError(false);
    setMigrationId(null);
    navigate('/upload', { replace: true });
  }, [navigate]);

  const refreshStatus = useCallback(async () => {
    const request = ++statusRequest.current;
    if (!migrationId) return;

    try {
      const next = await migrationApi.getStatus(migrationId);
      if (request === statusRequest.current) {
        setStatus(next);
        setStatusError(false);
      }
    } catch (error) {
      if (request !== statusRequest.current) return;
      setStatus(null);
      if ((error as { status?: number }).status === 404) {
        handleWorkspaceExpired();
      } else {
        setStatusError(true);
      }
    }
  }, [migrationId, handleWorkspaceExpired]);

  useEffect(() => {
    const onExpired = () => handleWorkspaceExpired();
    window.addEventListener('migration:workspace-expired', onExpired);
    return () => window.removeEventListener('migration:workspace-expired', onExpired);
  }, [handleWorkspaceExpired]);

  useEffect(() => {
    void refreshStatus();
    return () => { statusRequest.current += 1; };
  }, [refreshStatus, location.key, user?.role]);

  useEffect(() => {
    migrationApi.getHealth()
      .then(({ demo_mode }) => setDemoMode(demo_mode))
      .catch(() => setDemoMode(false));
  }, []);

  const tier3Count = status?.tier3_pending_count ?? 0;
  const unexplainedDollars = status?.unexplained_dollars_decimal;
  const currentStep = status?.current_step ?? 0;
  const domainsConfirmed = Boolean(status?.domains_confirmed);
  const activeDomains = status?.active_domains ?? [];
  const availableStep = Math.max(1, Math.min(currentStep + 1, status?.stale_from_step ?? 7));

  const steps = [
    { id: 'upload', displayNum: 1, pipelineStep: 1, requiresConfirmedDomains: false, name: 'Ingest Files', path: '/upload', icon: FileSpreadsheet },
    { id: 'domains', displayNum: 2, pipelineStep: 2, requiresConfirmedDomains: false, name: 'Domains', path: '/domains', icon: Layers },
    { id: 'profile', displayNum: 3, pipelineStep: 2, requiresConfirmedDomains: true, name: 'Profile & Mask', path: '/profile', icon: ShieldCheck },
    { id: 'mapping', displayNum: 4, pipelineStep: 3, requiresConfirmedDomains: true, name: 'AI Mapping', path: '/mapping', icon: Cpu },
    { id: 'validation', displayNum: 5, pipelineStep: 4, requiresConfirmedDomains: true, name: 'Rule Engine', path: '/validation', icon: CheckCircle2 },
    { id: 'dedup', displayNum: 6, pipelineStep: 5, requiresConfirmedDomains: true, name: 'Deduplication', path: '/dedup', icon: Users },
    { id: 'review', displayNum: 7, pipelineStep: 6, requiresConfirmedDomains: true, name: 'Review Queue', path: '/review-queue', icon: GitPullRequest, badge: tier3Count > 0 ? `${tier3Count}` : undefined },
    { id: 'report', displayNum: 8, pipelineStep: 7, requiresConfirmedDomains: false, name: 'Report & Sign-Off', path: '/report', icon: FileCheck },
  ];

  const handleRoleChange = async (event: React.FormEvent) => {
    event.preventDefault();
    setSwitching(true);
    setRoleError('');
    try {
      await login(roleSelection, rolePassword);
      setRolePassword('');
      roleDialog.current?.close();
    } catch (error) {
      setRoleError(error instanceof Error ? error.message : 'Unable to switch role.');
    } finally {
      setSwitching(false);
    }
  };

  const openRoleDialog = () => {
    setRoleError('');
    setRolePassword('');
    setRoleSelection(user?.role === 'controller' ? 'specialist' : 'controller');
    roleDialog.current?.showModal();
  };

  const liveAIProvider = status?.live_ai_available ? (status.ai_provider === "gemini" ? "Gemini" : "Claude") : undefined;
  const activeStep = steps.find((step) => step.path === location.pathname);
  const staleStep = steps.find((step) => step.requiresConfirmedDomains && step.pipelineStep === status?.stale_from_step);

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-[#0A1120] text-[#F1F5F9] md:flex-row">
      {/* 240px Fixed Left Sidebar */}
      <aside className="flex max-h-48 shrink-0 flex-col justify-between overflow-y-auto border-b border-[#243554] bg-[#111C33] md:max-h-none md:w-44 md:border-r xl:w-60">
        <div>
          {/* Brand Mark */}
          <div className="hidden border-b border-[#243554] p-4 lg:block">
            <div className="flex items-center space-x-2">
              <div className="w-8 h-8 rounded bg-[#14B8A6]/20 border border-[#14B8A6]/40 flex items-center justify-center text-[#14B8A6]">
                <ShieldCheck className="w-5 h-5" />
              </div>
              <div>
                <h1 className="font-bold text-sm tracking-wide text-[#F1F5F9]">Migration Copilot</h1>
                <p className="text-[10px] text-[#94A3B8]">AI-Verified Dealership Data</p>
              </div>
            </div>
          </div>

          {/* 7-Step Vertical Stepper */}
          <nav aria-label="Pipeline steps" className="flex gap-1 overflow-x-auto p-2 md:block md:space-y-1 md:p-3">
            <div className="hidden px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-[#94A3B8] md:block">
              Pipeline Steps
            </div>
            {steps.filter(step => user?.role !== 'viewer' || step.id === 'domains' || step.id === 'report').map((step) => {
              const locked =
                step.id === 'upload' || step.id === 'report'
                  ? false
                  : step.id === 'domains'
                    ? !migrationId
                    : !migrationId || !domainsConfirmed || step.pipelineStep > availableStep;
              const blocked = step.requiresConfirmedDomains && step.pipelineStep === 6 && tier3Count > 0;
              const isStale = Boolean(status?.stale_from_step && step.requiresConfirmedDomains && step.pipelineStep >= status.stale_from_step);
              const passed =
                step.id === 'upload'
                  ? currentStep >= 2
                  : step.id === 'domains'
                    ? domainsConfirmed
                    : step.id === 'profile'
                      ? domainsConfirmed && currentStep >= 3 && !blocked && !locked && !isStale
                      : step.id === 'report'
                        ? currentStep >= 7
                        : domainsConfirmed && step.pipelineStep <= currentStep && !blocked && !locked && !isStale;
              const Icon = locked ? Lock : blocked ? ShieldAlert : passed ? CheckCircle2 : step.icon;
              const label = locked ? 'Pending' : blocked ? 'Blocked' : passed ? 'Passed' :
                activeStep?.id === step.id ? 'In progress' : 'Ready';
              if (locked) {
                return (
                  <div key={step.id} aria-disabled="true"
                    className="flex shrink-0 items-center gap-2 px-2 py-2 text-xs text-[#94A3B8] md:px-3">
                    <span className="grid size-[22px] shrink-0 place-items-center rounded-full border border-[#243554] font-mono">{step.displayNum}</span>
                    <Icon className="size-4 shrink-0" aria-hidden="true" />
                    <span>{step.name}</span>
                    <span className="sr-only">{label}</span>
                  </div>
                );
              }
              return (
                <NavLink
                  key={step.id}
                  to={step.path}
                  className={({ isActive }) =>
                    `flex shrink-0 items-center justify-between rounded px-2 py-2 text-xs font-medium transition-colors md:px-3 ${
                      isActive
                        ? 'bg-[#192744] text-[#14B8A6] border-l-2 border-[#14B8A6]'
                        : 'text-[#94A3B8] hover:bg-[#192744]/50 hover:text-[#F1F5F9]'
                    }`
                  }
                >
                  <div className="flex items-center space-x-2.5">
                    <span className="grid size-[22px] shrink-0 place-items-center rounded-full border border-current font-mono text-[11px]">
                      {step.displayNum}
                    </span>
                    <Icon className={`w-4 h-4 flex-shrink-0 ${blocked ? 'text-[#F87171]' : passed ? 'text-[#4ADE80]' : ''}`} aria-hidden="true" />
                    <span className="sr-only">{label}</span>
                    <span>{step.name}</span>
                  </div>
                  {step.badge && (
                    <span className="bg-[#EF4444]/20 text-[#F87171] border border-[#EF4444]/40 text-[10px] px-1.5 py-0.5 rounded-full font-mono">
                      {step.badge}
                    </span>
                  )}
                </NavLink>
              );
            })}
          </nav>
        </div>

        {/* Bottom Utility Section */}
        <div className="p-3 border-t border-[#243554] space-y-2">
          <EvaluationModal migrationId={migrationId ?? localStorage.getItem('last_signed_migration_id')} />
          <div className="pt-2 flex items-center justify-between border-t border-[#243554]/60">
            {demoMode && <button
              onClick={openRoleDialog}
              className="flex items-center space-x-1.5 text-xs text-[#94A3B8] hover:text-[#14B8A6]"
              title="Switch Demo Role"
            >
              <Repeat className="w-3.5 h-3.5" />
              <span>Switch Role</span>
            </button>}
            <button
              onClick={async () => {
                await logout();
                navigate('/login');
              }}
              className="p-1 text-[#94A3B8] hover:text-[#EF4444]"
              title="Logout"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* 56px Top Utility Bar */}
        <header className="flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#243554] bg-[#111C33] px-3 py-2 lg:px-6">
          {/* Left: Active Migration ID & Privacy Wall Badge */}
          <div className="flex min-w-0 flex-wrap items-center gap-2 lg:gap-4">
            <div className="flex items-center space-x-2">
              <span className="text-xs text-[#94A3B8]">Migration:</span>
              <span className="font-mono text-xs text-[#F1F5F9] bg-[#192744] px-2 py-1 rounded border border-[#243554]">
                {migrationId ?? 'No active migration'}
              </span>
            </div>

            <button
              onClick={() => navigate('/profile')}
              disabled={!migrationId || !domainsConfirmed || user?.role === 'viewer'}
              className="flex items-center space-x-1.5 bg-[#14B8A6]/10 border border-[#14B8A6]/30 px-2.5 py-1 rounded text-xs text-[#14B8A6] enabled:hover:bg-[#14B8A6]/20 transition disabled:opacity-50"
              title={domainsConfirmed ? 'Click to inspect outbound metadata payload' : 'Confirm domains first to inspect outbound profile'}
            >
              <Shield className="w-3.5 h-3.5" />
              <span className="font-medium">Privacy Wall Active</span>
            </button>

            {domainsConfirmed && activeDomains.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5" aria-label="Confirmed active domains">
                <span className="text-[11px] text-[#94A3B8]">Active:</span>
                {activeDomains.map((dom) => (
                  <DomainBadge key={dom} domain={dom} />
                ))}
              </div>
            )}
          </div>

          {/* Right: Unexplained Dollars Pill & User Role */}
          <div className="flex min-w-0 flex-wrap items-center gap-2 lg:gap-4">
            {/* Unexplained Dollars Pill */}
            <button
              type="button"
              aria-live="polite"
              aria-atomic="true"
              disabled={availableStep < 6 || user?.role === 'viewer'}
              onClick={() => navigate('/review-queue?tier=3')}
              className={`flex items-center gap-1.5 rounded border px-3 py-1 font-mono text-xs font-semibold ${
                unexplainedDollars === undefined || currentStep < 6
                  ? 'border-[#243554] text-[#94A3B8]'
                  : unexplainedDollars !== '0.00'
                    ? 'border-[#EF4444]/40 bg-[#EF4444]/15 text-[#F87171]'
                    : 'border-[#22C55E]/40 bg-[#22C55E]/15 text-[#4ADE80]'
              }`}
            >
              {unexplainedDollars === undefined || currentStep < 6 ? <Circle className="size-3.5" /> :
                unexplainedDollars !== '0.00' ? <DollarSign className="size-3.5" /> : <CheckCircle2 className="size-3.5" />}
              <span>Unexplained Dollars: {unexplainedDollars === undefined || currentStep < 6
                ? 'Pending review' : formatDollars(unexplainedDollars)}</span>
            </button>

            <button
              disabled={!demoMode}
              onClick={openRoleDialog}
              className="flex items-center space-x-2 bg-[#192744] border border-[#243554] px-3 py-1 rounded text-xs enabled:hover:border-[#14B8A6] transition"
            >
              <span className="text-[#F1F5F9] font-medium">{user?.display_name}</span>
              <span className="uppercase text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#14B8A6]/20 text-[#14B8A6] border border-[#14B8A6]/30">
                {user?.role}
              </span>
            </button>
          </div>
        </header>

        {/* Page Content Viewport */}
        <main className="min-h-0 flex-1 overflow-auto bg-[#0A1120] p-3 sm:p-4 lg:p-6">
          {staleStep && user?.role !== 'viewer' && (
            <div role="status" className="mb-4 rounded border border-amber-500/50 p-3 text-sm text-amber-300">
              Pipeline results are out of date. <NavLink className="underline" to={staleStep.path}>
                Re-run {staleStep.name}
              </NavLink> to continue.
            </div>
          )}
          {user?.role === 'viewer' && !migrationId && !(location.pathname === '/report' && localStorage.getItem('last_signed_migration_id')) ? (
            <div className="mx-auto max-w-lg py-16">
              <h1 className="text-xl font-semibold">No active migration</h1>
              <p className="mt-2 text-sm text-[#94A3B8]">A migration specialist can start a migration. Signed reports will appear on the Report &amp; Sign-Off page.</p>
            </div>
          ) : user?.role === 'viewer' && location.pathname !== '/report' && location.pathname !== '/domains' ? <Navigate to="/report" replace /> :
            !migrationId && activeStep && (activeStep.id === 'domains' || activeStep.requiresConfirmedDomains) ? <Navigate to="/upload" replace /> :
              activeStep && activeStep.requiresConfirmedDomains && !status ? (
                statusError ? <div role="alert" className="flex items-center gap-3 text-sm text-[#F87171]">
                  Migration status could not be loaded.
                  <button onClick={refreshStatus} className="rounded border border-[#243554] px-3 py-1 text-[#F1F5F9]">Retry</button>
                </div> : <p role="status" className="text-sm text-[#94A3B8]">Loading migration status…</p>
              ) : activeStep && activeStep.requiresConfirmedDomains && status && !domainsConfirmed ? (
                <div role="status" className="mx-auto max-w-xl rounded-xl border border-[#F59E0B]/40 bg-[#111C33] p-6 space-y-3">
                  <p className="text-sm font-semibold text-[#FBBF24]">
                    Confirm detected domains before continuing to {activeStep.name}.
                  </p>
                  <p className="text-xs text-[#94A3B8]">
                    Review the header-detected source classifications and lock in active domains in Step 2 first.
                  </p>
                  <NavLink
                    to="/domains"
                    className="inline-flex items-center gap-1.5 rounded bg-[#14B8A6] px-4 py-2 text-xs font-semibold text-[#0A1120] hover:bg-[#0D9488]"
                  >
                    Go to Step 2: Review &amp; Confirm Domains
                  </NavLink>
                </div>
              ) : activeStep && activeStep.requiresConfirmedDomains && activeStep.pipelineStep > availableStep ? (
                <p role="status" className="text-sm text-[#94A3B8]">Complete the previous pipeline step to continue.</p>
              ) : <Outlet context={{
                migrationId, availableStep, liveAIProvider, setActiveMigration, clearActiveMigration, refreshStatus,
                migrationId, domainsConfirmed, activeDomains, setActiveMigration, clearActiveMigration, refreshStatus,
                openDemoRoleSwitcher: demoMode ? openRoleDialog : undefined,
              }} />}

        </main>
      </div>

      {/* Demo Role Switcher Modal */}
      {demoMode && (
        <dialog ref={roleDialog} aria-labelledby="switch-role-title"
          className="m-auto w-[calc(100%-2rem)] max-w-md rounded-xl border border-[#243554] bg-[#111C33] p-6 text-[#F1F5F9] shadow-2xl backdrop:bg-black/70">
            <h3 id="switch-role-title" className="text-base font-bold text-[#F1F5F9] mb-1">Switch Demo Role Profile</h3>
            <form onSubmit={handleRoleChange}>
            <div className="my-4 space-y-2" role="group" aria-label="Demo roles">
              {(['controller', 'specialist', 'admin', 'viewer'] as RoleType[]).map((r) => (
                <button
                  key={r}
                  type="button"
                  disabled={switching}
                  aria-pressed={roleSelection === r}
                  onClick={() => { setRoleSelection(r); setRolePassword(''); }}
                  className={`w-full flex items-center justify-between p-3 rounded-lg border text-left transition ${
                    roleSelection === r
                      ? 'border-[#14B8A6] bg-[#14B8A6]/10 text-[#F1F5F9]'
                      : 'border-[#243554] bg-[#192744]/60 text-[#94A3B8] hover:border-[#14B8A6]/50 hover:text-[#F1F5F9]'
                  }`}
                >
                  <div>
                    <div className="font-semibold text-xs capitalize text-[#F1F5F9]">{r}</div>
                    <div className="text-[11px] text-[#94A3B8]">
                      {r === 'controller' && 'Approves money discrepancies and signs reports'}
                      {r === 'specialist' && 'Uploads files, runs AI mapping, resolves non-financial Tier 2'}
                      {r === 'admin' && 'Full permissions across all functions for testing'}
                      {r === 'viewer' && 'Read-only access to report metrics and dashboard'}
                    </div>
                  </div>
                  {roleSelection === r && <CheckCircle2 className="w-4 h-4 text-[#14B8A6]" />}
                </button>
              ))}
            </div>
            <label className="block text-xs text-[#94A3B8]">
              Demo password
              <input type="password" autoComplete="current-password" required value={rolePassword}
                onChange={(event) => setRolePassword(event.target.value)}
                className="mt-1 block w-full rounded border border-[#243554] bg-[#192744] p-2 text-sm text-[#F1F5F9]" />
            </label>
            {roleError && <p role="alert" className="mt-3 text-xs text-[#F87171]">{roleError}</p>}
            <div className="mt-5 flex justify-end">
              <button
                type="button"
                onClick={() => roleDialog.current?.close()}
                className="px-4 py-1.5 text-xs text-[#94A3B8] hover:text-[#F1F5F9]"
              >
                Cancel
              </button>
              <button type="submit" disabled={switching}
                className="rounded bg-[#14B8A6] px-4 py-1.5 text-xs font-semibold text-[#0A1120] disabled:opacity-50">
                {switching ? 'Switching…' : 'Switch role'}
              </button>
            </div>
            </form>
        </dialog>
      )}
    </div>
  );
};
