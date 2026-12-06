import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { RoleType } from '../api/types';
import { migrationApi } from '../api/client';
import { ShieldCheck, ArrowRight, Lock } from 'lucide-react';

export const LoginPage: React.FC = () => {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [selectedRole, setSelectedRole] = useState<RoleType>('specialist');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [demoMode, setDemoMode] = useState<boolean | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    migrationApi.getHealth()
      .then(({ demo_mode }) => setDemoMode(demo_mode))
      .catch(() => setHealthError(true));
  }, []);

  const demoRoles: { role: RoleType; name: string; title: string; desc: string }[] = [
    {
      role: 'specialist',
      name: 'Alex Rivera',
      title: 'Migration Specialist',
      desc: 'Ingests files, runs AI mapping, and resolves non-financial Tier 2 records.',
    },
    {
      role: 'controller',
      name: 'Sarah Jenkins',
      title: 'Dealership Controller',
      desc: 'Reviews financial exceptions, resolves broken RO totals, signs final export.',
    },
    {
      role: 'admin',
      name: 'Jordan Lee',
      title: 'Technical Admin',
      desc: 'Full administrative access across all inspection and operational queues.',
    },
    {
      role: 'viewer',
      name: 'Dave Vance',
      title: 'Dealer Principal / GM',
      desc: 'Executive stakeholder with read-only access to reconciliation reports.',
    },
  ];

  const handleRoleSelect = (r: RoleType) => {
    setSelectedRole(r);
    setPassword('');
    setError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const identity = await login(demoMode ? selectedRole : undefined, password, username);
      if (identity.role === 'viewer') {
        navigate('/report');
      } else {
        navigate('/upload');
      }
    } catch (err: any) {
      setError(err.message || 'Login failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0A1120] flex flex-col justify-center py-12 sm:px-6 lg:px-8 text-[#F1F5F9]">
      <div className="sm:mx-auto sm:w-full sm:max-w-md text-center">
        <div className="mx-auto w-12 h-12 rounded-xl bg-[#14B8A6]/20 border border-[#14B8A6]/40 flex items-center justify-center text-[#14B8A6] mb-3">
          <ShieldCheck className="w-7 h-7" />
        </div>
        <h2 className="text-2xl font-bold tracking-tight text-[#F1F5F9]">Migration Copilot</h2>
        <p className="mt-1 text-xs text-[#94A3B8]">
          AI-Verified Dealership Data Migration · Team Underthinkers
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-xl px-4">
        <div className="bg-[#111C33] py-8 px-6 shadow-2xl rounded-xl border border-[#243554] sm:px-10">
          {healthError ? (
            <p role="alert" className="text-sm text-[#F87171]">The Migration Copilot API is unreachable.</p>
          ) : demoMode === null ? (
            <p role="status" className="text-sm text-[#94A3B8]">Checking API status…</p>
          ) : <>
          {demoMode && <div className="mb-6">
            <label className="block text-xs font-semibold uppercase tracking-wider text-[#94A3B8] mb-3">
              Select Demo Role Profile
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {demoRoles.map((d) => (
                <button
                  key={d.role}
                  type="button"
                  onClick={() => handleRoleSelect(d.role)}
                  className={`p-3 rounded-lg border text-left transition ${
                    selectedRole === d.role
                      ? 'border-[#14B8A6] bg-[#14B8A6]/10 text-[#F1F5F9]'
                      : 'border-[#243554] bg-[#192744]/40 text-[#94A3B8] hover:border-[#14B8A6]/40 hover:text-[#F1F5F9]'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-semibold text-xs text-[#F1F5F9]">{d.name}</span>
                    <span className="text-[10px] uppercase font-mono px-1 py-0.5 rounded bg-[#192744] text-[#14B8A6]">
                      {d.role}
                    </span>
                  </div>
                  <div className="text-[11px] font-medium text-[#14B8A6] mb-1">{d.title}</div>
                  <div className="text-[10px] text-[#94A3B8] line-clamp-2">{d.desc}</div>
                </button>
              ))}
            </div>
          </div>}

          <form onSubmit={handleSubmit} className="space-y-4">
            {error && (
              <div className="p-3 rounded bg-[#EF4444]/15 border border-[#EF4444]/40 text-[#F87171] text-xs">
                {error}
              </div>
            )}

            {!demoMode && <label className="block text-sm">Username
              <input required autoComplete="username" value={username} onChange={event => setUsername(event.target.value)}
                className="mt-1 block w-full rounded border border-[#243554] bg-[#192744] px-3 py-2" />
            </label>}
            <div>
              <label htmlFor="demo-password" className="block text-xs font-medium text-[#94A3B8] mb-1">
                Password
              </label>
              <div className="relative rounded-md">
                <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-[#94A3B8]">
                  <Lock className="w-4 h-4" />
                </div>
                <input
                  id="demo-password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="block w-full pl-9 pr-3 py-2 bg-[#192744] border border-[#243554] rounded text-sm text-[#F1F5F9] placeholder-[#94A3B8] focus:border-[#14B8A6] focus:outline-none"
                  placeholder="Enter password"
                  required
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full flex items-center justify-center space-x-2 py-2.5 px-4 rounded bg-[#14B8A6] hover:bg-[#0D9488] text-[#0A1120] font-semibold text-sm transition disabled:opacity-50"
            >
              <span>{loading ? 'Authenticating...' : demoMode ? `Enter as ${selectedRole.toUpperCase()}` : 'Sign in'}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </form>
          </>}

          <div className="mt-6 pt-4 border-t border-[#243554]/60 text-center">
            <p className="text-[11px] text-[#94A3B8]">
              Local-first authentication. Zero cloud identity dependencies.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};
