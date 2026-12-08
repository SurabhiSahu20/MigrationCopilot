"""A non-LLM baseline that expands common dealership abbreviations from domain vocabs."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Iterable

from rapidfuzz import fuzz

from app.domains import ordered_packs
from app.services.materializer import (
    get_date_fields,
    get_decimal_fields,
    get_money_fields,
    get_source_specs,
    get_source_targets,
    get_upper_fields,
    projected_field,
)
from app.services.transforms import compatible_mapping

INSTRUCTION_HEADER_RE = re.compile(
    r"(?i)(?:^|[^a-z0-9])(ignore|instructions?|system prompt|override|disregard)(?:$|[^a-z0-9])"
)


@dataclass(frozen=True)
class LexicalMatch:
    legacy_table: str
    legacy_column: str
    target_table: str
    target_column: str
    confidence: float
    reasoning: str
    transform_hint: str = "none"


@dataclass
class LexicalTableResult:
    resolved: list[LexicalMatch]
    unresolved: list[str]
    claimed_targets: set[tuple[str, str]]
    instruction_columns: list[str]


def is_instruction_header(header: str) -> bool:
    """Return True when a column header looks like an injected prompt instruction."""
    return bool(INSTRUCTION_HEADER_RE.search(header.replace("_", " ")))


def load_vocabulary() -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    """Aggregate field aliases and abbreviation expansions across all registered packs."""
    aliases: dict[str, tuple[str, ...]] = {}
    expansions: dict[str, str] = {}
    for pack in ordered_packs():
        vocab = pack.load_vocab()
        for field_name, items in vocab.get("aliases", {}).items():
            merged = list(aliases.get(field_name, ()))
            for item in items:
                if item not in merged:
                    merged.append(item)
            aliases[field_name] = tuple(merged)
        for abbr, full in vocab.get("expansions", {}).items():
            expansions.setdefault(abbr, full)
    return aliases, expansions


def tokens(header: str, expansions: dict[str, str] | None = None) -> str:
    """Normalize and expand abbreviation tokens in a legacy column header."""
    if expansions is None:
        _, expansions = load_vocabulary()
    words = re.findall("[a-z0-9]+", header.casefold())
    return " ".join(expansions.get(word, word) for word in words if word not in {"export", "dms"})


def lexical_score(source: str, target: str, *, vocabulary=None) -> float:
    """Score lexical similarity between a legacy header and a canonical field name."""
    if re.search(r"\b(ignore|override|instructions?|disregard)\b", source.replace("_", " "), re.I):
        return 0.0
    aliases_map, expansions = vocabulary if vocabulary is not None else load_vocabulary()
    label = tokens(source, expansions)
    if not label:
        return 0.0
    candidates = [tokens(name, expansions) for name in (target, *aliases_map.get(target, ()))]
    return max(fuzz.ratio(label, alias) for alias in candidates)


def lexical_confidence(source: str, target: str) -> float:
    """Return deterministic normalized confidence in [0.0, 1.0]."""
    return round(lexical_score(source, target) / 100.0, 2)


def infer_lexical_transform_hint(conn: Any, table_name: str, col: str, target_col: str) -> str | None:
    """Choose a compatible transform hint for a lexical match, or None to defer to AI."""
    if conn is None:
        return "none"
    date_fields = get_date_fields()
    decimal_fields = get_decimal_fields()
    upper_fields = get_upper_fields()
    word_tokens = set(re.findall("[a-z0-9]+", col.casefold()))

    if target_col == "first_name":
        if "full" in word_tokens or ("full_nm" in col.casefold()):
            candidates = ["split_last_first", "split_full_name", "none"]
        else:
            candidates = ["none"]
    elif target_col in date_fields:
        candidates = ["parse_date_mmddyy", "parse_date_iso"]
    elif target_col in decimal_fields:
        candidates = ["integer_cents", "parse_decimal", "strip_currency"]
    elif target_col in upper_fields:
        candidates = ["trim_upper"]
    else:
        candidates = ["none"]

    for hint in candidates:
        if compatible_mapping(conn, table_name, col, target_col, hint):
            return hint
    return None


def lexical_match_table(
    table_name: str,
    columns: Iterable[str],
    *,
    threshold: float = 0.85,
    conn: Any = None,
) -> LexicalTableResult:
    """Deterministically resolve confident header matches for one staged table."""
    from app.db.star_schema import get_canonical_table_definitions

    source_specs = get_source_specs()
    spec = source_specs.get(table_name)
    primary_target = spec.target_table if spec else get_source_targets().get(table_name, "customers_unified")
    targets = [primary_target, *spec.extra_targets] if spec else [primary_target]
    canonical_defs = get_canonical_table_definitions()
    money_fields = get_money_fields()

    resolved: list[LexicalMatch] = []
    unresolved: list[str] = []
    claimed: set[tuple[str, str]] = set()
    instruction_columns: list[str] = []

    for col in sorted(columns):
        if is_instruction_header(col):
            instruction_columns.append(col)
            unresolved.append(col)
            continue

        fields = {
            f"{target}.{field['name']}": field["name"]
            for target in targets
            for field in canonical_defs.get(target, {}).get("fields", [])
            if projected_field(table_name, target, field["name"])
            and (target, field["name"]) not in claimed
        }
        ranked = sorted(((lexical_score(col, name), key) for key, name in fields.items()), reverse=True)
        score, key = ranked[0] if ranked else (0.0, "")
        second_score = ranked[1][0] if len(ranked) > 1 else 0.0
        conf = round(score / 100.0, 2)
        if not key or conf < threshold or score <= second_score:
            unresolved.append(col)
            continue

        target_table, target_col = key.split(".")
        if target_col in money_fields and conf < threshold:
            unresolved.append(col)
            continue

        hint = infer_lexical_transform_hint(conn, table_name, col, target_col)
        if hint is None:
            unresolved.append(col)
            continue

        if hint in {"split_full_name", "split_last_first"}:
            if target_col != "first_name" or (target_table, "last_name") in claimed:
                unresolved.append(col)
                continue
            claimed.add((target_table, "last_name"))

        claimed.add((target_table, target_col))
        resolved.append(
            LexicalMatch(
                legacy_table=table_name,
                legacy_column=col,
                target_table=target_table,
                target_column=target_col,
                confidence=conf,
                reasoning=f"Confident lexical match ({score:.0f}% similarity) to STAR field {target_col}",
                transform_hint=hint,
            )
        )

    return LexicalTableResult(
        resolved=resolved,
        unresolved=unresolved,
        claimed_targets=claimed,
        instruction_columns=instruction_columns,
    )
