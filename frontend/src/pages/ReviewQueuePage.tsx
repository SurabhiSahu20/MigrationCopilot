/**
 * ReviewQueuePage — Controller review queue with tabbed tier views, keyboard
 * navigation (J/K/A/R/Esc), live unexplained dollars counter, and DiffCard
 * side-by-side inspection for every routed item.
 *
 * Per Errata §2.7: Keyboard shortcuts disabled when focus is in textarea/input.
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  GitPullRequest,
  AlertTriangle,
  Loader2,
  Keyboard,
  RefreshCw,
} from 'lucide-react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { DOMAIN_FILTER_OPTIONS, inferTableDomain } from '../components/DomainBadge';
import { TierBadge } from '../components/TierBadge';
import { useMigration } from '../components/Layout';
import { useAuth } from '../context/AuthContext';
import { reviewApi } from '../api/client';
import { AutoAppliedRecord, ReviewDecision, ReviewItem } from '../api/types';
import { DiffCard } from '../components/DiffCard';
import { ExceptionInvestigator } from '../components/ExceptionInvestigator';

type TabKey = 'tier1' | 'tier2' | 'tier3' | 'resolved';

export const ReviewQueuePage: React.FC = () => {
  const { user } = useAuth();
  const { migrationId, refreshStatus, openDemoRoleSwitcher } = useMigration();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const domainFilter = searchParams.get('domain') || 'all';
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [routing, setRouting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selection, setSelection] = useState<{ tab: TabKey; locationKey: string }>({
    tab: 'tier3', locationKey: location.key,
  });
  const activeTab = selection.locationKey !== location.key && new URLSearchParams(location.search).get('tier') === '3'
    ? 'tier3' : selection.tab;
  const [focusedIdx, setFocusedIdx] = useState(0);
  const [autoApplied, setAutoApplied] = useState<AutoAppliedRecord[]>([]);
  const [tier3PendingCount, setTier3PendingCount] = useState(0);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const fetchQueue = useCallback(async () => {
    if (!migrationId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await reviewApi.getQueue(migrationId);
      setItems(res.items);
      setAutoApplied(res.auto_applied);
      setTier3PendingCount(res.tier3_pending_count);
    } catch (e: any) {
      setError(e.message || 'Failed to load review queue');
    } finally {
      setLoading(false);
    }
  }, [migrationId]);

  const handleRunRouting = async () => {
    if (!migrationId) return;
    setRouting(true);
    setError(null);
    try {
      await reviewApi.runRouting(migrationId);
      await Promise.all([fetchQueue(), refreshStatus()]);
    } catch (e: any) {
      setError(e.message || 'Routing failed');
    } finally {
      setRouting(false);
    }
  };

  useEffect(() => {
    void fetchQueue();
  }, [fetchQueue]);

  useEffect(() => {
    if (new URLSearchParams(location.search).get('tier') === '3') {
      setFocusedIdx(0);
    }
  }, [location.key, location.search]);

  const setDomainFilter = (domain: string) => {
    const next = new URLSearchParams(searchParams);
    if (domain === 'all') next.delete('domain');
    else next.set('domain', domain);
    setSearchParams(next, { replace: true });
    setFocusedIdx(0);
  };

  const matchesItemDomain = (item: ReviewItem, filter: string) => {
    if (filter === 'all') return true;
    const dom = item.domain ?? 'core';
    if (filter === 'cross_domain') return dom === 'cross_domain';
    return dom === filter || (item.related_domains ?? []).includes(filter);
  };

  const domainScopedItems = items.filter((item) => matchesItemDomain(item, domainFilter));
  const domainScopedAutoApplied = autoApplied.filter(
    (record) => domainFilter === 'all' || inferTableDomain(record.entity_table) === domainFilter
  );

  // Filter items by active tab
  const filteredItems = domainScopedItems.filter((item) => {
    if (activeTab === 'tier3') return item.tier === 3 && item.status === 'PENDING';
    if (activeTab === 'tier2') return item.tier === 2 && item.status === 'PENDING';
    return activeTab === 'resolved' && item.status !== 'PENDING';
  });

  const tier3Count = domainScopedItems.filter((i) => i.tier === 3 && i.status === 'PENDING').length;
  const tier2Count = domainScopedItems.filter((i) => i.tier === 2 && i.status === 'PENDING').length;
  const resolvedCount = domainScopedItems.filter((i) => i.status !== 'PENDING').length;

  // Clamp focused index
  useEffect(() => {
    if (focusedIdx >= filteredItems.length) {
      setFocusedIdx(Math.max(0, filteredItems.length - 1));
    }
  }, [filteredItems.length, focusedIdx]);

  const focusedId = filteredItems[focusedIdx]?.review_id;
  const [investigationTarget, setInvestigationTarget] = useState<string>();
  useEffect(() => {
    if (!investigationTarget) return;
    const index = filteredItems.findIndex(item => item.review_id === investigationTarget);
    if (index === -1) return;
    setFocusedIdx(index);
    containerRef.current?.querySelector(`[data-review-id="${investigationTarget}"]`)?.scrollIntoView({ block: 'nearest' });
    setInvestigationTarget(undefined);
  }, [filteredItems, investigationTarget]);
  const handleDecide = async (reviewId: string, decision: ReviewDecision) => {
    if (!migrationId) return;
    await reviewApi.decide(reviewId, decision);
    await Promise.all([fetchQueue(), refreshStatus()]);
  };

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey) return;
      const key = event.key.toLowerCase();
      if (key === 'escape') {
        setShowShortcuts(false);
        return;
      }
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || target.closest('input, textarea, select, dialog'))) return;
      if (!focusedId || !['a', 'r', 'j', 'k'].includes(key)) return;

      event.preventDefault();
      if (key === 'j' || key === 'k') {
        const next = Math.max(0, Math.min(filteredItems.length - 1, focusedIdx + (key === 'j' ? 1 : -1)));
        setFocusedIdx(next);
        containerRef.current?.querySelector(`[data-review-id="${filteredItems[next].review_id}"]`)
          ?.scrollIntoView({ block: 'nearest' });
        return;
      }

      const card = containerRef.current?.querySelector(`[data-review-id="${focusedId}"]`);
      const button = card?.querySelector<HTMLButtonElement>(key === 'a' ? '[data-approve]' : '[data-reject]');
      if (button && !button.disabled) button.click();
      else card?.querySelector<HTMLTextAreaElement>('textarea:not(:disabled)')?.focus();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [filteredItems, focusedId, focusedIdx]);

  return (
    <div className="space-y-5" ref={containerRef}>
      {/* Page Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-[#F1F5F9] flex items-center space-x-2">
            <GitPullRequest className="w-5 h-5 text-[#14B8A6]" />
            <span>Step 7 of 8: Controller Review Queue</span>
          </h1>
          <p className="text-xs text-[#94A3B8] mt-1">
            Side-by-side diff inspection and controller resolution of financial exceptions.
          </p>
        </div>
        <div className="flex items-center space-x-3">
          {/* Keyboard shortcut toggle */}
          <button
            onClick={() => setShowShortcuts(!showShortcuts)}
            className="p-2 rounded text-[#94A3B8] hover:text-[#14B8A6] hover:bg-[#192744] transition"
            title="Keyboard shortcuts"
          >
            <Keyboard className="w-4 h-4" />
          </button>
          {/* Route / Refresh */}
          {user?.role !== 'viewer' && <button
            onClick={handleRunRouting}
            disabled={routing}
            className="flex items-center space-x-1.5 px-3 py-1.5 rounded text-xs font-semibold
              bg-[#14B8A6]/15 border border-[#14B8A6]/40 text-[#14B8A6]
              hover:bg-[#14B8A6]/25 disabled:opacity-50 transition"
          >
            {routing ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            <span>Run Routing</span>
          </button>}
        </div>
      </div>

      {/* Keyboard Shortcuts Info */}
      {showShortcuts && (
        <div className="bg-[#111C33] border border-[#243554] rounded-lg p-3 text-xs text-[#94A3B8] grid grid-cols-5 gap-3">
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">J</kbd>{' '}
            Next item
          </div>
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">K</kbd>{' '}
            Prev item
          </div>
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">A</kbd>{' '}
            Approve or focus note
          </div>
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">R</kbd>{' '}
            Reject or focus note
          </div>
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">Esc</kbd>{' '}
            Close shortcuts
          </div>
        </div>
      )}

      {tier3PendingCount > 0 && (
        <div className="flex items-center gap-1.5 text-xs text-[#F87171]">
          <AlertTriangle className="size-3.5" />
          <span>{tier3PendingCount} Tier 3 blocker{tier3PendingCount !== 1 ? 's' : ''} remaining</span>
        </div>
      )}

      {/* Error */}
      {error && (
        <div role="alert" className="bg-[#EF4444]/10 border border-[#EF4444]/30 rounded-lg px-4 py-2 text-xs text-[#F87171]">
          {error}
        </div>
      )}

      {migrationId && (user?.role === 'controller' || user?.role === 'admin') && (tier3Count + tier2Count > 0) &&
        <ExceptionInvestigator key={`${migrationId}:${domainFilter}:${tier3Count}:${tier2Count}`}
          migrationId={migrationId} domain={domainFilter} items={domainScopedItems}
          onOpen={item => {
            setSelection({ tab: item.tier === 3 ? 'tier3' : 'tier2', locationKey: location.key });
            setInvestigationTarget(item.review_id);
          }} />}

      {/* Domain Filter Pills */}
      <div className="flex flex-wrap items-center gap-2">
        {DOMAIN_FILTER_OPTIONS.map((opt) => {
          const count = items.filter((item) => matchesItemDomain(item, opt.key)).length;
          return (
            <button
              key={opt.key}
              type="button"
              onClick={() => setDomainFilter(opt.key)}
              className={`rounded border px-2.5 py-1 text-xs font-semibold transition ${
                domainFilter === opt.key
                  ? 'border-[#14B8A6] bg-[#14B8A6]/15 text-[#14B8A6]'
                  : 'border-[#243554] bg-[#192744] text-[#94A3B8] hover:text-[#F1F5F9]'
              }`}
            >
              {opt.label} ({count})
            </button>
          );
        })}
      </div>

      {/* Tabs */}
      <div className="flex space-x-1 border-b border-[#243554]">
        {([
          { key: 'tier1' as TabKey, label: 'Tier 1 Auto-Applied', count: domainScopedAutoApplied.length, color: 'text-[#4ADE80]' },
          { key: 'tier3' as TabKey, label: 'Tier 3 Blockers', count: tier3Count, color: 'text-[#F87171]' },
          { key: 'tier2' as TabKey, label: 'Tier 2 One-Click', count: tier2Count, color: 'text-[#FBBF24]' },
          { key: 'resolved' as TabKey, label: 'Resolved History', count: resolvedCount, color: 'text-[#4ADE80]' },
        ]).map((tab) => (
          <button
            key={tab.key}
            aria-pressed={activeTab === tab.key}
            onClick={() => {
              setSelection({ tab: tab.key, locationKey: location.key });
              setFocusedIdx(0);
            }}
            className={`px-4 py-2 text-xs font-semibold border-b-2 transition ${
              activeTab === tab.key
                ? `${tab.color} border-current`
                : 'text-[#94A3B8] border-transparent hover:text-[#F1F5F9]'
            }`}
          >
            {tab.label}
            <span
              className={`ml-1.5 font-mono text-[10px] px-1.5 py-0.5 rounded-full ${
                activeTab === tab.key
                  ? 'bg-[#192744]'
                  : 'bg-[#192744]/50'
              }`}
            >
              {tab.count}
            </span>
          </button>
        ))}
      </div>

      {/* Loading */}
      {loading && (
        <div role="status" className="flex items-center justify-center py-12 text-[#94A3B8] text-xs space-x-2">
          <Loader2 className="w-4 h-4 animate-spin" />
          <span>Loading review queue...</span>
        </div>
      )}

      {/* Empty State */}
      {!loading && (activeTab === 'tier1' ? domainScopedAutoApplied.length === 0 : filteredItems.length === 0) && (
        <div className="text-center py-12 text-[#94A3B8]">
          <GitPullRequest className="w-8 h-8 mx-auto mb-2 opacity-40" />
          <p className="text-sm">
            {items.length === 0 && autoApplied.length === 0
              ? 'No items routed yet. Run the routing engine first.'
              : activeTab === 'tier1' ? 'No records auto-applied.' : 'No review items in this view.'}
          </p>
        </div>
      )}

      {!loading && activeTab === 'tier1' && domainScopedAutoApplied.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-[#243554] bg-[#111C33] p-4">
          <TierBadge tier={1} />
          <table className="mt-3 w-full text-left text-xs">
            <thead className="text-[#94A3B8]">
              <tr>
                <th scope="col" className="p-2">Record</th>
                <th scope="col" className="p-2">Entity</th>
                <th scope="col" className="p-2 text-right">Legacy total</th>
                <th scope="col" className="p-2 text-right">Verified total</th>
              </tr>
            </thead>
            <tbody>
              {domainScopedAutoApplied.map((record) => (
                <tr key={`${record.entity_table}:${record.record_ref}`} className="border-t border-[#243554]">
                  <td className="p-2 font-mono">{record.record_ref}</td>
                  <td className="p-2">{record.entity_table}</td>
                  <td className="p-2 text-right font-mono">${record.legacy_amount}</td>
                  <td className="p-2 text-right font-mono">${record.verified_amount}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* DiffCards */}
      {!loading && (
        <div className="space-y-4">
          {filteredItems.map((item, idx) => (
            <DiffCard
              key={item.review_id}
              item={item}
              userRole={user?.role || 'viewer'}
              onDecide={handleDecide}
              onSwitchToController={openDemoRoleSwitcher}
              isFocused={idx === focusedIdx}
            />
          ))}
        </div>
      )}
    </div>
  );
};

export default ReviewQueuePage;
