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
  CheckCircle2,
  DollarSign,
  Loader2,
  Keyboard,
  RefreshCw,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { reviewApi } from '../api/client';
import { ReviewItem } from '../api/types';
import { DiffCard } from '../components/DiffCard';

type TabKey = 'tier3' | 'tier2' | 'resolved';

const MIGRATION_ID = 'MIG-2026-DEMO';

export const ReviewQueuePage: React.FC = () => {
  const { user } = useAuth();
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [routing, setRouting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey>('tier3');
  const [focusedIdx, setFocusedIdx] = useState(0);
  const [unexplainedDollars, setUnexplainedDollars] = useState(0);
  const [tier3PendingCount, setTier3PendingCount] = useState(0);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const fetchQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await reviewApi.getQueue(MIGRATION_ID);
      setItems(res.items);
      setUnexplainedDollars(res.unexplained_dollars);
      setTier3PendingCount(res.tier3_pending_count);
    } catch (e: any) {
      setError(e.message || 'Failed to load review queue');
    } finally {
      setLoading(false);
    }
  }, []);

  const handleRunRouting = async () => {
    setRouting(true);
    setError(null);
    try {
      await reviewApi.runRouting(MIGRATION_ID);
      await fetchQueue();
    } catch (e: any) {
      setError(e.message || 'Routing failed');
    } finally {
      setRouting(false);
    }
  };

  useEffect(() => {
    fetchQueue();
  }, [fetchQueue]);

  // Filter items by active tab
  const filteredItems = items.filter((item) => {
    if (activeTab === 'tier3') return item.tier === 3 && item.status === 'PENDING';
    if (activeTab === 'tier2') return item.tier === 2 && item.status === 'PENDING';
    return item.status !== 'PENDING';
  });

  const tier3Count = items.filter((i) => i.tier === 3 && i.status === 'PENDING').length;
  const tier2Count = items.filter((i) => i.tier === 2 && i.status === 'PENDING').length;
  const resolvedCount = items.filter((i) => i.status !== 'PENDING').length;

  // Clamp focused index
  useEffect(() => {
    if (focusedIdx >= filteredItems.length) {
      setFocusedIdx(Math.max(0, filteredItems.length - 1));
    }
  }, [filteredItems.length, focusedIdx]);

  // Scroll focused card into view
  useEffect(() => {
    if (filteredItems.length === 0) return;
    const target = containerRef.current?.querySelector(
      `[data-review-id="${filteredItems[focusedIdx]?.review_id}"]`
    );
    target?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [focusedIdx, filteredItems]);

  // Handle decide
  const handleDecide = async (
    reviewId: string,
    decision: string,
    decisionNote: string,
    resolvedAmount?: number,
    actionType?: string
  ) => {
    try {
      const res = await reviewApi.decide(
        MIGRATION_ID,
        reviewId,
        decision,
        decisionNote,
        resolvedAmount,
        actionType
      );
      setUnexplainedDollars(res.unexplained_dollars);
      await fetchQueue();
    } catch (e: any) {
      setError(e.message || 'Decision failed');
    }
  };

  // Keyboard shortcuts — Errata §2.7: disabled in textarea/input
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (document.activeElement?.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'input' || tag === 'select') return;

      switch (e.key.toLowerCase()) {
        case 'j':
          e.preventDefault();
          setFocusedIdx((prev) => Math.min(prev + 1, filteredItems.length - 1));
          break;
        case 'k':
          e.preventDefault();
          setFocusedIdx((prev) => Math.max(prev - 1, 0));
          break;
        case 'a': {
          // Focus the approve button on the focused card
          const card = containerRef.current?.querySelector(
            `[data-review-id="${filteredItems[focusedIdx]?.review_id}"]`
          );
          const btn = card?.querySelector('button[title="Approve"]') as HTMLButtonElement | null;
          btn?.click();
          break;
        }
        case 'r': {
          const card = containerRef.current?.querySelector(
            `[data-review-id="${filteredItems[focusedIdx]?.review_id}"]`
          );
          const btn = card?.querySelector('button[title="Reject"]') as HTMLButtonElement | null;
          btn?.click();
          break;
        }
        case 'escape':
          setShowShortcuts(false);
          break;
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [filteredItems, focusedIdx]);

  return (
    <div className="space-y-5" ref={containerRef}>
      {/* Page Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-[#F1F5F9] flex items-center space-x-2">
            <GitPullRequest className="w-5 h-5 text-[#14B8A6]" />
            <span>Step 6: Controller Review Queue</span>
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
          <button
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
            <span>{items.length === 0 ? 'Run Routing' : 'Re-Route'}</span>
          </button>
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
            Approve focused
          </div>
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">R</kbd>{' '}
            Reject focused
          </div>
          <div>
            <kbd className="bg-[#192744] px-1.5 py-0.5 rounded font-mono text-[#F1F5F9]">Esc</kbd>{' '}
            Close shortcuts
          </div>
        </div>
      )}

      {/* Live Unexplained Dollars Counter */}
      <div className="flex items-center space-x-4">
        <div
          className={`flex items-center space-x-2 px-4 py-2 rounded-lg border text-sm font-mono font-bold ${
            unexplainedDollars > 0
              ? 'bg-[#EF4444]/10 border-[#EF4444]/40 text-[#F87171]'
              : 'bg-[#22C55E]/10 border-[#22C55E]/40 text-[#4ADE80]'
          }`}
        >
          <DollarSign className="w-4 h-4" />
          <span>Unexplained: ${unexplainedDollars.toFixed(2)}</span>
        </div>
        {tier3PendingCount > 0 && (
          <div className="flex items-center space-x-1.5 text-xs text-[#F87171]">
            <AlertTriangle className="w-3.5 h-3.5" />
            <span>{tier3PendingCount} Tier 3 blocker{tier3PendingCount !== 1 ? 's' : ''} remaining</span>
          </div>
        )}
        {unexplainedDollars === 0 && items.length > 0 && (
          <div className="flex items-center space-x-1.5 text-xs text-[#4ADE80]">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>All dollars reconciled — ready for sign-off</span>
          </div>
        )}
      </div>

      {/* Error */}
      {error && (
        <div className="bg-[#EF4444]/10 border border-[#EF4444]/30 rounded-lg px-4 py-2 text-xs text-[#F87171]">
          {error}
        </div>
      )}

      {/* Tabs */}
      <div className="flex space-x-1 border-b border-[#243554]">
        {([
          { key: 'tier3' as TabKey, label: 'Tier 3 Blockers', count: tier3Count, color: 'text-[#F87171]' },
          { key: 'tier2' as TabKey, label: 'Tier 2 One-Click', count: tier2Count, color: 'text-[#FBBF24]' },
          { key: 'resolved' as TabKey, label: 'Resolved History', count: resolvedCount, color: 'text-[#4ADE80]' },
        ]).map((tab) => (
          <button
            key={tab.key}
            onClick={() => {
              setActiveTab(tab.key);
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
        <div className="flex items-center justify-center py-12 text-[#94A3B8] text-xs space-x-2">
          <Loader2 className="w-4 h-4 animate-spin" />
          <span>Loading review queue...</span>
        </div>
      )}

      {/* Empty State */}
      {!loading && filteredItems.length === 0 && (
        <div className="text-center py-12 text-[#94A3B8]">
          <GitPullRequest className="w-8 h-8 mx-auto mb-2 opacity-40" />
          <p className="text-sm">
            {items.length === 0
              ? 'No items routed yet. Run the routing engine first.'
              : `No ${activeTab === 'resolved' ? 'resolved' : 'pending'} items in this tier.`}
          </p>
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
              isFocused={idx === focusedIdx}
            />
          ))}
        </div>
      )}
    </div>
  );
};

export default ReviewQueuePage;
