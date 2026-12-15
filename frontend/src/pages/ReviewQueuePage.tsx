/**
 * ReviewQueuePage — Controller review queue with tabbed tier views, keyboard
 * navigation (J/K/A/R/Esc), live unexplained dollars counter, and DiffCard
 * side-by-side inspection for every routed item.
 *
 * Keyboard shortcuts are disabled when focus is in a textarea or input.
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  GitPullRequest,
  AlertTriangle,
  Loader2,
  Keyboard,
  RefreshCw,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { DOMAIN_FILTER_OPTIONS, inferTableDomain } from '../components/DomainBadge';
import { formatDollars } from '../components/ControlTotalsTable';
import { TierBadge } from '../components/TierBadge';
import { useMigration } from '../components/Layout';
import { useAuth } from '../context/AuthContext';
import { reviewApi } from '../api/client';
import { AutoAppliedRecord, Investigation, ReviewDecision, ReviewItem } from '../api/types';
import { DiffCard } from '../components/DiffCard';
import { ExceptionInvestigator } from '../components/ExceptionInvestigator';
import { getRuleFilterKey, getRuleLabel } from '../utils/ruleLabels';

type TabKey = 'tier1' | 'tier2' | 'tier3' | 'resolved';
type SortKey = 'default' | 'dollar_desc' | 'error_asc' | 'money_first';
type ViewMode = 'list' | 'grouped';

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
  const [ruleFilter, setRuleFilter] = useState('all');
  const [sortBy, setSortBy] = useState<SortKey>('default');
  const [viewMode, setViewMode] = useState<ViewMode>('list');
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [investigationState, setInvestigationState] = useState<{ key: string; data: Investigation } | null>(null);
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
    setRuleFilter('all');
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
  const tabItems = domainScopedItems.filter((item) => {
    if (activeTab === 'tier3') return item.tier === 3 && item.status === 'PENDING';
    if (activeTab === 'tier2') return item.tier === 2 && item.status === 'PENDING';
    return activeTab === 'resolved' && item.status !== 'PENDING';
  });

  const ruleCountMap = new Map<string, { key: string; label: string; count: number }>();
  for (const item of tabItems) {
    const key = getRuleFilterKey(item);
    const existing = ruleCountMap.get(key);
    if (existing) {
      existing.count += 1;
    } else {
      ruleCountMap.set(key, { key, label: getRuleLabel(item.rule_id, item.entity_table), count: 1 });
    }
  }
  const ruleOptions = Array.from(ruleCountMap.values());
  const activeRuleFilter = ruleFilter === 'all' || ruleCountMap.has(ruleFilter) ? ruleFilter : 'all';

  const ruleFilteredItems = activeRuleFilter === 'all'
    ? tabItems
    : tabItems.filter((item) => getRuleFilterKey(item) === activeRuleFilter);

  const filteredItems = sortBy === 'default'
    ? ruleFilteredItems
    : [...ruleFilteredItems].sort((a, b) => {
        if (sortBy === 'dollar_desc') {
          return Math.abs(Number(b.dollar_delta || 0)) - Math.abs(Number(a.dollar_delta || 0));
        }
        if (sortBy === 'error_asc') {
          return getRuleLabel(a.rule_id, a.entity_table).localeCompare(getRuleLabel(b.rule_id, b.entity_table));
        }
        return (b.touches_money ? 1 : 0) - (a.touches_money ? 1 : 0);
      });

  const tier3Count = domainScopedItems.filter((i) => i.tier === 3 && i.status === 'PENDING').length;
  const tier2Count = domainScopedItems.filter((i) => i.tier === 2 && i.status === 'PENDING').length;
  const resolvedCount = domainScopedItems.filter((i) => i.status !== 'PENDING').length;
  const investigationKey = `${migrationId ?? ''}:${domainFilter}:${tier3Count}:${tier2Count}`;
  const activeInvestigation = investigationState?.key === investigationKey ? investigationState.data : undefined;
  const canInvestigate = Boolean(migrationId) && (user?.role === 'controller' || user?.role === 'admin') && (tier3Count + tier2Count > 0);

  useEffect(() => {
    if (viewMode !== 'grouped' || !canInvestigate || !migrationId || activeInvestigation) return;
    let cancelled = false;
    reviewApi.investigate(migrationId, domainFilter)
      .then((data) => {
        if (!cancelled) {
          setInvestigationState({ key: investigationKey, data });
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [viewMode, canInvestigate, migrationId, domainFilter, investigationKey, activeInvestigation]);

  const groupMap = new Map<string, {
    key: string;
    ruleId: string | null;
    entityTable: string;
    label: string;
    items: ReviewItem[];
    totalDollarImpact: number;
  }>();
  for (const item of filteredItems) {
    const groupKey = `${getRuleFilterKey(item)}::${item.entity_table}`;
    const existing = groupMap.get(groupKey);
    const impact = Math.abs(Number(item.dollar_delta || 0));
    if (existing) {
      existing.items.push(item);
      existing.totalDollarImpact += impact;
    } else {
      groupMap.set(groupKey, {
        key: groupKey,
        ruleId: item.rule_id ?? null,
        entityTable: item.entity_table,
        label: getRuleLabel(item.rule_id, item.entity_table),
        items: [item],
        totalDollarImpact: impact,
      });
    }
  }
  const groupedSections = Array.from(groupMap.values()).map((group) => {
    const matched = group.ruleId
      ? activeInvestigation?.groups.find((g) => g.rule === group.ruleId && g.entity_table === group.entityTable)
      : undefined;
    return { ...group, investigationGroup: matched };
  });

  const navigableItems = viewMode === 'grouped'
    ? groupedSections.flatMap((group) => group.items)
    : filteredItems;

  // Clamp focused index
  useEffect(() => {
    if (focusedIdx >= navigableItems.length) {
      setFocusedIdx(Math.max(0, navigableItems.length - 1));
    }
  }, [navigableItems.length, focusedIdx]);

  const focusedId = navigableItems[focusedIdx]?.review_id;
  const [investigationTarget, setInvestigationTarget] = useState<string>();
  useEffect(() => {
    if (!investigationTarget) return;
    const index = navigableItems.findIndex(item => item.review_id === investigationTarget);
    if (index === -1) return;
    setFocusedIdx(index);
    containerRef.current?.querySelector(`[data-review-id="${investigationTarget}"]`)?.scrollIntoView?.({ block: 'nearest' });
    setInvestigationTarget(undefined);
  }, [navigableItems, investigationTarget]);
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
        const next = Math.max(0, Math.min(navigableItems.length - 1, focusedIdx + (key === 'j' ? 1 : -1)));
        setFocusedIdx(next);
        containerRef.current?.querySelector(`[data-review-id="${navigableItems[next].review_id}"]`)
          ?.scrollIntoView?.({ block: 'nearest' });
        return;
      }

      const card = containerRef.current?.querySelector(`[data-review-id="${focusedId}"]`);
      const button = card?.querySelector<HTMLButtonElement>(key === 'a' ? '[data-approve]' : '[data-reject]');
      if (button && !button.disabled) button.click();
      else card?.querySelector<HTMLTextAreaElement>('textarea:not(:disabled)')?.focus();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [navigableItems, focusedId, focusedIdx]);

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
        <ExceptionInvestigator key={investigationKey}
          migrationId={migrationId} domain={domainFilter} items={domainScopedItems}
          externalResult={activeInvestigation}
          onResult={data => setInvestigationState({ key: investigationKey, data })}
          onOpen={item => {
            setSelection({ tab: item.tier === 3 ? 'tier3' : 'tier2', locationKey: location.key });
            setRuleFilter('all');
            const gKey = `${getRuleFilterKey(item)}::${item.entity_table}`;
            setCollapsedGroups(prev => ({ ...prev, [gKey]: false }));
            setInvestigationTarget(item.review_id);
          }} />}

      {/* Domain Filter Pills & Error-Type / Sort / View Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3">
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

        {activeTab !== 'tier1' && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              aria-label="Filter by error type"
              value={activeRuleFilter}
              onChange={(e) => { setRuleFilter(e.target.value); setFocusedIdx(0); }}
              className="rounded border border-[#243554] bg-[#192744] px-2.5 py-1 text-xs text-[#F1F5F9] focus:border-[#14B8A6] outline-none"
            >
              <option value="all">All error types</option>
              {ruleOptions.map((opt) => (
                <option key={opt.key} value={opt.key}>
                  {opt.label} ({opt.count})
                </option>
              ))}
            </select>

            <select
              aria-label="Sort review items"
              value={sortBy}
              onChange={(e) => { setSortBy(e.target.value as SortKey); setFocusedIdx(0); }}
              className="rounded border border-[#243554] bg-[#192744] px-2.5 py-1 text-xs text-[#F1F5F9] focus:border-[#14B8A6] outline-none"
            >
              <option value="default">Default</option>
              <option value="dollar_desc">Dollar impact (high → low)</option>
              <option value="error_asc">Error type (A → Z)</option>
              <option value="money_first">Money items first</option>
            </select>

            <div className="inline-flex rounded border border-[#243554] bg-[#192744] p-0.5" role="group" aria-label="Queue view mode">
              <button
                type="button"
                aria-pressed={viewMode === 'list'}
                onClick={() => { setViewMode('list'); setFocusedIdx(0); }}
                className={`rounded px-2.5 py-0.5 text-xs font-semibold transition ${
                  viewMode === 'list' ? 'bg-[#14B8A6] text-[#0A1120]' : 'text-[#94A3B8] hover:text-[#F1F5F9]'
                }`}
              >
                List
              </button>
              <button
                type="button"
                aria-pressed={viewMode === 'grouped'}
                onClick={() => { setViewMode('grouped'); setFocusedIdx(0); }}
                className={`rounded px-2.5 py-0.5 text-xs font-semibold transition ${
                  viewMode === 'grouped' ? 'bg-[#14B8A6] text-[#0A1120]' : 'text-[#94A3B8] hover:text-[#F1F5F9]'
                }`}
              >
                Grouped by root cause
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="flex space-x-1 border-b border-[#243554]">
        {([
          { key: 'tier1' as TabKey, label: 'Tier 1 Auto-Applied', count: domainScopedAutoApplied.length, color: 'text-[#4ADE80]' },
          { key: 'tier2' as TabKey, label: 'Tier 2 One-Click', count: tier2Count, color: 'text-[#FBBF24]' },
          { key: 'tier3' as TabKey, label: 'Tier 3 Blockers', count: tier3Count, color: 'text-[#F87171]' },
          { key: 'resolved' as TabKey, label: 'Resolved History', count: resolvedCount, color: 'text-[#4ADE80]' },
        ]).map((tab) => (
          <button
            key={tab.key}
            aria-pressed={activeTab === tab.key}
            onClick={() => {
              setSelection({ tab: tab.key, locationKey: location.key });
              setRuleFilter('all');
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
      {!loading && activeTab !== 'tier1' && viewMode === 'list' && (
        <div className="space-y-4">
          {filteredItems.map((item) => (
            <DiffCard
              key={item.review_id}
              item={item}
              userRole={user?.role || 'viewer'}
              onDecide={handleDecide}
              onSwitchToController={openDemoRoleSwitcher}
              isFocused={item.review_id === focusedId}
            />
          ))}
        </div>
      )}

      {!loading && activeTab !== 'tier1' && viewMode === 'grouped' && groupedSections.length > 0 && (
        <div className="space-y-4">
          {groupedSections.map((group) => {
            const collapsed = Boolean(collapsedGroups[group.key]);
            return (
              <section key={group.key} className="rounded-xl border border-[#243554] bg-[#111C33] p-4 space-y-3">
                <button
                  type="button"
                  aria-expanded={!collapsed}
                  onClick={() => setCollapsedGroups((prev) => ({ ...prev, [group.key]: !collapsed }))}
                  className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
                >
                  <div className="flex items-center gap-2">
                    {collapsed ? <ChevronRight className="h-4 w-4 text-[#94A3B8]" /> : <ChevronDown className="h-4 w-4 text-[#94A3B8]" />}
                    <span className="text-sm font-semibold text-[#F1F5F9]">{group.label}</span>
                    <span className="rounded-full bg-[#192744] px-2 py-0.5 font-mono text-[11px] text-[#CBD5E1]">
                      {group.items.length}
                    </span>
                    <span className="text-xs text-[#94A3B8]">{group.entityTable.replace(/_/g, ' ')}</span>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="font-mono text-[#F87171]">
                      Impact: {formatDollars(group.totalDollarImpact.toFixed(2))}
                    </span>
                    {group.investigationGroup && activeInvestigation && (
                      <span className="rounded border border-[#14B8A6]/40 bg-[#14B8A6]/10 px-2 py-0.5 text-[11px] text-[#5EEAD4]">
                        {activeInvestigation.source === 'live' ? 'AI-ranked checks' : 'Rule-based checks'}
                      </span>
                    )}
                  </div>
                </button>

                {!collapsed && group.investigationGroup && (
                  <div className="rounded-lg border border-[#243554] bg-[#0A1120] p-3 text-xs text-[#CBD5E1] space-y-1.5">
                    {group.investigationGroup.source_fields.length > 0 && (
                      <p className="break-words text-[#94A3B8]">
                        Shared source mappings: {group.investigationGroup.source_fields.join(', ')}
                      </p>
                    )}
                    <ol className="list-decimal pl-5 space-y-0.5">
                      {group.investigationGroup.checks.map((check) => (
                        <li key={check}>{check}</li>
                      ))}
                    </ol>
                  </div>
                )}

                {!collapsed && (
                  <div className="space-y-4">
                    {group.items.map((item) => (
                      <DiffCard
                        key={item.review_id}
                        item={item}
                        userRole={user?.role || 'viewer'}
                        onDecide={handleDecide}
                        onSwitchToController={openDemoRoleSwitcher}
                        isFocused={item.review_id === focusedId}
                      />
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default ReviewQueuePage;
