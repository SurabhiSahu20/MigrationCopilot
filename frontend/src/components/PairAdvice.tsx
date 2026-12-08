import type { DuplicatePairAdvice } from '../api/types';

export function PairAdvice({ pair }: { pair: DuplicatePairAdvice }) {
  const evidence = pair.evidence;
  const support = [
    evidence.phone_exact && 'Same phone', evidence.email_exact && 'Same email',
    evidence.address_exact && 'Same address',
    evidence.address_abbreviation_only && 'Address differs only by abbreviations',
    evidence.nickname_equivalent && 'Known nickname match', evidence.surname_transposition && 'Transposed surname letters',
    evidence.shared_vin_count > 0 && 'Shared vehicle reference',
  ].filter(Boolean);
  const caution = [
    evidence.suffix_mismatch && 'Conflicting name suffixes',
    evidence.phone_last_four_only && 'Phone match is limited to the last four digits',
    evidence.surname_edit_distance > 1 && 'Surnames differ by multiple characters',
  ].filter(Boolean);
  const label = { merge: 'Merge', keep_separate: 'Keep separate', escalate: 'Needs more evidence' }[pair.recommendation.decision];
  const source = { live: 'Live AI', guard: 'Suffix rule', deterministic: 'Rule-based review' }[pair.source];

  return <article className="rounded border border-[#243554] p-3 text-xs text-[#CBD5E1] space-y-1">
    <h3 className="font-semibold">{pair.first_id} / {pair.second_id} · {pair.score}% similarity</h3>
    <p className="text-[#5EEAD4]">{label} · {source}</p>
    <p>Supports a match: {support.join(', ') || 'No strong matching signal'}</p>
    <p>Reasons for caution: {caution.join(', ') || 'No conflict flagged by these checks'}</p>
    {pair.proposed_cluster && <p>Proposed cluster: {pair.proposed_cluster}</p>}
  </article>;
}
