"""A non-LLM baseline that expands common dealership abbreviations from domain vocabs."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from app.domains import ordered_packs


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
