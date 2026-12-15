import type { ReviewItem } from '../api/types';

export const RULE_LABELS: Record<string, string> = {
  RULE_VIN_001: 'Invalid VIN',
  RULE_ODO_002: 'Odometer went backwards',
  RULE_RO_003: "RO total doesn't match its lines",
  RULE_RO_008: "RO line total doesn't add up",
  RULE_GL_004: 'Unbalanced GL journal',
  RULE_FK_005_PRE: 'Missing customer or vehicle link',
  RULE_FK_005_POST: 'Missing customer or vehicle link',
  RULE_FK_005_CLOSED: 'Missing customer or vehicle link',
  RULE_TYPE_006: 'Non-standard date',
  RULE_MONEY_007: 'Customer balance at risk in merge',
  INV_001: 'Duplicate stock number',
  INV_002: 'Invalid inventory VIN',
  INV_003: 'Invalid inventory cost or floor-plan balance',
  INV_004: 'Invalid inventory sold or acquired date',
  INV_005: 'Floor-plan balance exceeds cost or missing lender',
  INV_006: 'Inventory acquired date in the future',
  INV_STATUS_UNMAPPED: 'Unmapped inventory status code',
  XD_001: 'Cross-domain inventory VIN missing from vehicle master',
  XD_002: 'Cross-domain inventory cost vs GL balance mismatch',
  XD_003: 'Cross-domain floor-plan balance vs GL payable mismatch',
  XD_004: 'Cross-domain customer-owned stock conflict',
};

export function getRuleFilterKey(item: Pick<ReviewItem, 'rule_id' | 'entity_table'>): string {
  if (item.rule_id) return item.rule_id;
  if (item.entity_table === 'customers_unified') return '__CUSTOMER_DEDUP__';
  return '__OTHER__';
}

export function getRuleLabel(ruleId: string | null | undefined, entityTable?: string): string {
  if (!ruleId) {
    return entityTable === 'customers_unified' ? 'Possible duplicate customer' : 'Other review item';
  }
  return RULE_LABELS[ruleId] ?? ruleId;
}
