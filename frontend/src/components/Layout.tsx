import React, { useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { RoleType } from '../api/types';
import {
  FileSpreadsheet,
  ShieldCheck,
  Cpu,
  CheckCircle2,
  Users,
  GitPullRequest,
  FileCheck,
  DollarSign,
  LogOut,
  Repeat,
  Shield,
  BarChart3
} from 'lucide-react';

interface LayoutProps {
  migrationId?: string;
  unexplainedDollars?: number;
  tier3Count?: number;
  onOpenPrivacyDrawer?: () => void;
  onOpenEvalModal?: () => void;
}

export const Layout: React.FC<LayoutProps> = ({
  migrationId = "MIG-2026-DEMO",
  unexplainedDollars = 0.00,
  tier3Count = 0,
  onOpenPrivacyDrawer,
  onOpenEvalModal,
}) => {
  const { user, logout, switchRole } = useAuth();
  const navigate = useNavigate();
  const [roleModalOpen, setRoleModalOpen] = useState(false);

  const steps = [
    { num: 1, name: 'Ingest Files', path: '/upload', icon: FileSpreadsheet },
    { num: 2, name: 'Profile & Mask', path: '/profile', icon: ShieldCheck },
    { num: 3, name: 'AI Mapping', path: '/mapping', icon: Cpu },
    { num: 4, name: 'Rule Engine', path: '/validation', icon: CheckCircle2 },
    { num: 5, name: 'Deduplication', path: '/dedup', icon: Users },
    { num: 6, name: 'Review Queue', path: '/review-queue', icon: GitPullRequest, badge: tier3Count > 0 ? `${tier3Count}` : undefined },
    { num: 7, name: 'Report & Sign-Off', path: '/report', icon: FileCheck },
  ];

  const handleRoleChange = async (newRole: RoleType) => {
    await switchRole(newRole);
    setRoleModalOpen(false);
  };

  return (
    <div className="flex h-screen bg-[#0A1120] text-[#F1F5F9] overflow-hidden">
      {/* 240px Fixed Left Sidebar */}
      <aside className="w-[240px] flex-shrink-0 bg-[#111C33] border-r border-[#243554] flex flex-col justify-between">
        <div>
          {/* Brand Mark */}
          <div className="p-4 border-b border-[#243554]">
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
          <nav className="p-3 space-y-1">
            <div className="px-2 py-1 text-[11px] font-semibold tracking-wider text-[#94A3B8] uppercase">
              Pipeline Steps
            </div>
            {steps.map((step) => {
              const Icon = step.icon;
              return (
                <NavLink
                  key={step.num}
                  to={step.path}
                  className={({ isActive }) =>
                    `flex items-center justify-between px-3 py-2 rounded text-xs font-medium transition-colors ${
                      isActive
                        ? 'bg-[#192744] text-[#14B8A6] border-l-2 border-[#14B8A6]'
                        : 'text-[#94A3B8] hover:bg-[#192744]/50 hover:text-[#F1F5F9]'
                    }`
                  }
                >
                  <div className="flex items-center space-x-2.5">
                    <span className="font-mono text-[11px] w-4 text-center opacity-70">
                      {step.num}
                    </span>
                    <Icon className="w-4 h-4 flex-shrink-0" />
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
          {onOpenEvalModal && (
            <button
              onClick={onOpenEvalModal}
              className="w-full flex items-center space-x-2 px-3 py-2 rounded text-xs text-[#94A3B8] hover:bg-[#192744] hover:text-[#F1F5F9] transition"
            >
              <BarChart3 className="w-4 h-4 text-[#14B8A6]" />
              <span>Evaluation Metrics</span>
            </button>
          )}

          <div className="pt-2 flex items-center justify-between border-t border-[#243554]/60">
            <button
              onClick={() => setRoleModalOpen(true)}
              className="flex items-center space-x-1.5 text-xs text-[#94A3B8] hover:text-[#14B8A6]"
              title="Switch Demo Role"
            >
              <Repeat className="w-3.5 h-3.5" />
              <span>Switch Role</span>
            </button>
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
        <header className="h-14 bg-[#111C33] border-b border-[#243554] px-6 flex items-center justify-between flex-shrink-0">
          {/* Left: Active Migration ID & Privacy Wall Badge */}
          <div className="flex items-center space-x-4">
            <div className="flex items-center space-x-2">
              <span className="text-xs text-[#94A3B8]">Migration:</span>
              <span className="font-mono text-xs text-[#F1F5F9] bg-[#192744] px-2 py-1 rounded border border-[#243554]">
                {migrationId}
              </span>
            </div>

            <button
              onClick={onOpenPrivacyDrawer}
              className="flex items-center space-x-1.5 bg-[#14B8A6]/10 border border-[#14B8A6]/30 px-2.5 py-1 rounded text-xs text-[#14B8A6] hover:bg-[#14B8A6]/20 transition"
              title="Click to inspect outbound metadata payload"
            >
              <Shield className="w-3.5 h-3.5" />
              <span className="font-medium">Privacy Wall Active</span>
              <span className="text-[10px] opacity-80">(0 B PII Outbound)</span>
            </button>
          </div>

          {/* Right: Unexplained Dollars Pill & User Role */}
          <div className="flex items-center space-x-4">
            {/* Unexplained Dollars Pill */}
            <div
              className={`flex items-center space-x-1.5 px-3 py-1 rounded text-xs font-mono font-semibold border ${
                unexplainedDollars > 0
                  ? 'bg-[#EF4444]/15 border-[#EF4444]/40 text-[#F87171]'
                  : 'bg-[#22C55E]/15 border-[#22C55E]/40 text-[#4ADE80]'
              }`}
            >
              <DollarSign className="w-3.5 h-3.5" />
              <span>Unexplained: ${unexplainedDollars.toFixed(2)}</span>
            </div>

            {/* User Role Chip */}
            <button
              onClick={() => setRoleModalOpen(true)}
              className="flex items-center space-x-2 bg-[#192744] border border-[#243554] px-3 py-1 rounded text-xs hover:border-[#14B8A6] transition"
            >
              <span className="text-[#F1F5F9] font-medium">{user?.display_name || 'Guest'}</span>
              <span className="uppercase text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#14B8A6]/20 text-[#14B8A6] border border-[#14B8A6]/30">
                {user?.role}
              </span>
            </button>
          </div>
        </header>

        {/* Page Content Viewport */}
        <main className="flex-1 overflow-y-auto p-6 bg-[#0A1120]">
          <Outlet />
        </main>
      </div>

      {/* Demo Role Switcher Modal */}
      {roleModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-[#111C33] border border-[#243554] rounded-xl max-w-md w-full p-6 shadow-2xl">
            <h3 className="text-base font-bold text-[#F1F5F9] mb-1">Switch Demo Role Profile</h3>
            <p className="text-xs text-[#94A3B8] mb-4">
              Instantly test separation of duties between Specialist and Controller.
            </p>
            <div className="space-y-2">
              {(['controller', 'specialist', 'admin', 'viewer'] as RoleType[]).map((r) => (
                <button
                  key={r}
                  onClick={() => handleRoleChange(r)}
                  className={`w-full flex items-center justify-between p-3 rounded-lg border text-left transition ${
                    user?.role === r
                      ? 'border-[#14B8A6] bg-[#14B8A6]/10 text-[#F1F5F9]'
                      : 'border-[#243554] bg-[#192744]/60 text-[#94A3B8] hover:border-[#14B8A6]/50 hover:text-[#F1F5F9]'
                  }`}
                >
                  <div>
                    <div className="font-semibold text-xs capitalize text-[#F1F5F9]">{r}</div>
                    <div className="text-[11px] text-[#94A3B8]">
                      {r === 'controller' && 'Approves money discrepancies & signs SHA-256 package'}
                      {r === 'specialist' && 'Uploads files, runs AI mapping, resolves non-financial Tier 2'}
                      {r === 'admin' && 'Full permissions across all functions for testing'}
                      {r === 'viewer' && 'Read-only access to report metrics and dashboard'}
                    </div>
                  </div>
                  {user?.role === r && <CheckCircle2 className="w-4 h-4 text-[#14B8A6]" />}
                </button>
              ))}
            </div>
            <div className="mt-5 flex justify-end">
              <button
                onClick={() => setRoleModalOpen(false)}
                className="px-4 py-1.5 text-xs text-[#94A3B8] hover:text-[#F1F5F9]"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
