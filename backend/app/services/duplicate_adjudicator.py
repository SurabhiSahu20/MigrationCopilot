"""Local pair descriptors and read-only AI advice for uncertain matches."""

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from rapidfuzz import fuzz
from rapidfuzz.distance import DamerauLevenshtein, Levenshtein

from app.config import settings
from app.services.ai_provider import GuardedProvider, live_available, model_name

logger = logging.getLogger(__name__)
Department = Literal["SALES", "SERVICE", "ACCOUNTING"]
NICKNAMES = {"bob": "robert", "bobby": "robert", "bill": "william", "will": "william",
             "liz": "elizabeth", "beth": "elizabeth", "kate": "katherine", "jim": "james"}
ABBREVIATIONS = {"st": "street", "rd": "road", "ave": "avenue", "dr": "drive", "apt": "apartment"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


class PairEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    surname_edit_distance: int = Field(ge=0)
    surname_transposition: bool
    nickname_equivalent: bool
    address_exact: bool = False
    address_abbreviation_only: bool
    phone_exact: bool
    phone_last_four_only: bool
    email_exact: bool
    suffix_mismatch: bool
    shared_vin_count: int = Field(ge=0)
    departments: tuple[Department, Department]


class DuplicateAdvice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["merge", "keep_separate", "escalate"]
    confidence: float = Field(ge=0, le=1)
    rationale_codes: list[Literal["name_variant", "contact_agreement", "shared_vehicle", "suffix_conflict",
                                  "evidence_conflict", "insufficient_evidence"]] = Field(min_length=1, max_length=6)


class DuplicatePairAdvice(BaseModel):
    first_id: str
    second_id: str
    score: float
    proposed_cluster: str | None
    evidence: PairEvidence
    source: Literal["live", "guard", "deterministic"]
    recommendation: DuplicateAdvice


def local_advice(evidence):
    if evidence.suffix_mismatch:
        return DuplicateAdvice(decision="keep_separate", confidence=1, rationale_codes=["suffix_conflict"]), "guard"
    return DuplicateAdvice(decision="escalate", confidence=0, rationale_codes=["insufficient_evidence"]), "deterministic"


def surname(record):
    parts = re.findall(r"\w+", record["lname"].casefold())
    suffix = parts.pop() if parts and parts[-1] in SUFFIXES else ""
    return " ".join(parts), suffix


def suffix_conflict(a, b):
    return surname(a)[1] != surname(b)[1]


def describe_pair(a, b):
    first_a, first_b = a["fname"].casefold(), b["fname"].casefold()
    last_a, last_b = surname(a)[0], surname(b)[0]
    address_a = re.findall(r"\w+", a["address"].casefold())
    address_b = re.findall(r"\w+", b["address"].casefold())
    phone_exact = bool(a["phone"] and a["phone"] == b["phone"])
    return PairEvidence(
        surname_edit_distance=DamerauLevenshtein.distance(last_a, last_b),
        surname_transposition=last_a != last_b and DamerauLevenshtein.distance(last_a, last_b) == 1
        and Levenshtein.distance(last_a, last_b) == 2,
        nickname_equivalent=bool(first_a and first_b and first_a != first_b
                                 and NICKNAMES.get(first_a, first_a) == NICKNAMES.get(first_b, first_b)),
        address_exact=bool(address_a and address_a == address_b),
        address_abbreviation_only=bool(address_a and address_a != address_b
            and [ABBREVIATIONS.get(word, word) for word in address_a]
            == [ABBREVIATIONS.get(word, word) for word in address_b]),
        phone_exact=phone_exact, phone_last_four_only=not phone_exact and len(a["phone"]) >= 4
        and len(b["phone"]) >= 4 and a["phone"][-4:] == b["phone"][-4:],
        email_exact=bool(a["email"] and a["email"] == b["email"]),
        suffix_mismatch=suffix_conflict(a, b),
        shared_vin_count=len(a.get("vins", set()) & b.get("vins", set())),
        departments=(a["dept"], b["dept"]),
    )


def weighted_score(a, b):
    full_a, full_b = (f"{r['fname']} {r['lname']}".strip().lower() for r in (a, b))
    return (0.40 * fuzz.token_sort_ratio(full_a, full_b)
            + 0.30 * fuzz.ratio(a["phone"], b["phone"])
            + 0.20 * fuzz.ratio(a["email"], b["email"])
            + 0.10 * fuzz.token_set_ratio(a["address"].lower(), b["address"].lower()))


async def adjudicate(evidence, raw_tokens, *, workspace=None):
    if evidence.suffix_mismatch or settings.AI_MODE != "live" or not live_available():
        return local_advice(evidence)
    evidence_json = evidence.model_dump(mode="json")
    provider = GuardedProvider("live", {"feature": "duplicate_advice"}, raw_tokens, workspace=workspace)
    try:
        content, _, _, _, _ = await provider.send({
            "model": model_name(),
            "max_tokens": 300,
            "system": "Assess a possible duplicate using only supplied evidence categories. Return advisory output; escalate uncertain cases.",
            "messages": [{"role": "user", "content": json.dumps(evidence_json)}],
            "tools": [{"name": "advise", "description": "Propose a pair disposition.",
                       "input_schema": DuplicateAdvice.model_json_schema()}],
            "tool_choice": {"type": "tool", "name": "advise"},
        })
        candidate = next(block.input for block in content if block.type == "tool_use" and block.name == "advise")
        advice = DuplicateAdvice.model_validate(candidate)
        corroboration = evidence.email_exact or evidence.phone_exact or evidence.shared_vin_count > 0
        if advice.decision == "merge" and not corroboration:
            return local_advice(evidence)
        return advice, "live"
    except Exception as exc:
        logger.warning("Duplicate advice unavailable (%s)", type(exc).__name__)
        return local_advice(evidence)
