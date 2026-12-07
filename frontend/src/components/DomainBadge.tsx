import React from 'react';

export const DOMAIN_META: Record<string, { label: string; className: string }> = {
  core: {
    label: 'Core',
    className: 'border-[#38BDF8]/40 bg-[#38BDF8]/15 text-[#7DD3FC]',
  },
  inventory: {
    label: 'Inventory',
    className: 'border-[#A78BFA]/40 bg-[#A78BFA]/15 text-[#C4B5FD]',
  },
  service: {
    label: 'Service',
    className: 'border-[#14B8A6]/40 bg-[#14B8A6]/15 text-[#5EEAD4]',
  },
  accounting: {
    label: 'Accounting',
    className: 'border-[#F59E0B]/40 bg-[#F59E0B]/15 text-[#FCD34D]',
  },
  cross_domain: {
    label: 'Cross-Domain',
    className: 'border-[#F472B6]/40 bg-[#F472B6]/15 text-[#F9A8D4]',
  },
};

export const DOMAIN_FILTER_OPTIONS = [
  { key: 'all', label: 'All Domains' },
  { key: 'core', label: 'Core' },
  { key: 'inventory', label: 'Inventory' },
  { key: 'service', label: 'Service' },
  { key: 'accounting', label: 'Accounting' },
  { key: 'cross_domain', label: 'Cross-Domain' },
] as const;

const TABLE_DOMAIN_MAP: Record<string, string> = {
  raw_customers_sales: 'core',
  raw_customers_service: 'core',
  raw_customers_accounting: 'core',
  raw_vehicles: 'core',
  customers_unified: 'core',
  vehicles: 'core',
  raw_inventory: 'inventory',
  inventory_units: 'inventory',
  raw_repair_orders: 'service',
  raw_ro_lines: 'service',
  repair_orders: 'service',
  ro_lines: 'service',
  raw_gl_journals: 'accounting',
  gl_journals: 'accounting',
  gl_journal_lines: 'accounting',
};

export function inferTableDomain(tableName: string): string {
  return TABLE_DOMAIN_MAP[tableName] ?? 'core';
}

export const DomainBadge: React.FC<{ domain?: string; relatedDomains?: string[] }> = ({
  domain = 'core',
  relatedDomains,
}) => {
  const pill = (key: string) => {
    const meta = DOMAIN_META[key] ?? {
      label: key,
      className: 'border-[#243554] bg-[#192744] text-[#94A3B8]',
    };
    return (
      <span
        key={key}
        className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${meta.className}`}
      >
        {meta.label}
      </span>
    );
  };

  if (domain === 'cross_domain' && relatedDomains && relatedDomains.length > 0) {
    return (
      <span className="inline-flex flex-wrap items-center gap-1">
        {pill('cross_domain')}
        {relatedDomains.map((related) => pill(related))}
      </span>
    );
  }

  return pill(domain);
};
