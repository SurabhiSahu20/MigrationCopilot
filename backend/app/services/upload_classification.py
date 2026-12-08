"""Classify external data by header evidence, with explicit assignment for ambiguity."""

import csv
from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO, StringIO
import os
from pathlib import Path
import re
from statistics import pvariance
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
import pandas as pd
import yaml
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string
from defusedxml.ElementTree import iterparse
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError
from openpyxl.utils.exceptions import InvalidFileException

from app.domains import ordered_packs
from app.services.materializer import get_source_specs, get_source_targets, get_target_tables, projected_field
from app.services.upload_limits import (
    MAX_CELL_CHARS,
    MAX_CELLS,
    MAX_COLUMNS,
    MAX_FILE_BYTES,
    MAX_ROWS,
    MAX_XLSX_COMPRESSION_RATIO,
    MAX_XLSX_ENTRIES,
    MAX_XLSX_ENTRY_BYTES,
    MAX_XLSX_UNCOMPRESSED_BYTES,
)

CSV_ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")
CSV_DELIMITERS = (",", ";", "|", "\t")
DELIMITER_NAMES = {",": "comma", ";": "semicolon", "|": "pipe", "\t": "tab"}
DELIMITER_PRIORITY = {",": 0, ";": 1, "\t": 2, "|": 3}
MAX_DELIMITER_SAMPLE_CHARS = 65_536


CLASSIFICATION_CONFIG_PATH = Path(__file__).resolve().parents[1] / "domains" / "classification_config.yaml"


@dataclass(frozen=True)
class ClassificationThresholds:
    id_weight: float = 0.40
    required_weight: float = 0.35
    alias_weight: float = 0.25
    alias_saturation_count: int = 3
    detected_min_score: float = 0.60
    detected_min_margin: float = 0.15


CLASSIFICATION_CONFIG = ClassificationThresholds()


@dataclass(frozen=True)
class Candidate:
    raw_table: str
    domain: str
    score: float
    matched_id_headers: list[str]
    matched_required: list[str]
    matched_alias_headers: list[str]
    missing_required: list[str]


@dataclass(frozen=True)
class ClassificationOutcome:
    verdict: str  # DETECTED | AMBIGUOUS | UNRECOGNIZED
    detected_raw_table: str | None
    detected_domain: str | None
    score: float | None
    candidates: list[Candidate]
    suggested_raw_table: str | None
    missing_required: list[str] = field(default_factory=list)
    collision: bool = False


@dataclass(frozen=True)
class ParsedUpload:
    frame: pd.DataFrame
    encoding: str
    delimiter: str | None
    warnings: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def _load_classification_normalization() -> tuple[frozenset[str], bool]:
    if not CLASSIFICATION_CONFIG_PATH.is_file():
        return frozenset({"DMS", "EXPORT", "TBL", "FLD", "FIELD", "COL", "COLUMN", "CENTS"}), True
    raw = yaml.safe_load(CLASSIFICATION_CONFIG_PATH.read_text(encoding="utf-8")) or {}
    noise = frozenset(str(tok).upper() for tok in raw.get("noise_tokens", ()))
    strip_nums = bool(raw.get("strip_pure_numeric_position_tokens", True))
    return noise, strip_nums


# Normalize header spelling only. File names never influence classification.
def header_key(value) -> str:
    return re.sub("[^A-Z0-9]", "", str(value).upper())


def header_keys(value) -> set[str]:
    """Return both exact compact key and noise-stripped general-tokenized key."""
    text = str(value).strip()
    compact = header_key(text)
    if not compact:
        return set()
    keys = {compact}
    split_camel = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    raw_tokens = re.findall(r"[A-Za-z0-9]+", split_camel)
    if not raw_tokens:
        return keys
    noise_tokens, strip_nums = _load_classification_normalization()
    filtered: list[str] = []
    for tok in raw_tokens:
        up = tok.upper()
        if up in noise_tokens:
            continue
        if strip_nums and up.isdigit():
            continue
        if not filtered or filtered[-1] != up:
            filtered.append(up)
    if filtered:
        keys.add("".join(filtered))
    return keys


def _supporting_alias_keys(pack, raw_table: str) -> set[str]:
    """Collect normalized supporting field & alias keys for one pack source table."""
    spec = get_source_specs().get(raw_table)
    target_tables = get_target_tables()
    vocab = pack.load_vocab()
    aliases = vocab.get("aliases", {})
    allowed_fields: set[str] = set()
    if spec is not None:
        for t_name in (spec.target_table, *spec.extra_targets):
            target = target_tables.get(t_name)
            if target is not None:
                for fname in target.projected_field_names():
                    if projected_field(raw_table, t_name, fname):
                        allowed_fields.add(fname)
    keys: set[str] = set()
    for fname in allowed_fields:
        keys |= header_keys(fname)
        for alias in aliases.get(fname, ()):
            keys |= header_keys(alias)
    return keys


def verdict_from_candidates(
    candidates: list[Candidate],
    *,
    config: ClassificationThresholds = CLASSIFICATION_CONFIG,
) -> str:
    """Determine DETECTED | AMBIGUOUS | UNRECOGNIZED from sorted candidates."""
    if not candidates:
        return "UNRECOGNIZED"
    top = candidates[0]
    margin_ok = len(candidates) == 1 or (top.score - candidates[1].score) >= config.detected_min_margin
    if top.score >= config.detected_min_score and margin_ok:
        return "DETECTED"
    return "AMBIGUOUS"


def evaluate_required_groups(
    col_keys: list[tuple[str, set[str]]],
    rule: dict,
) -> tuple[list[str], list[str], float]:
    """Evaluate required_any and required_all_groups against tokenized column headers."""
    req_groups: list[tuple[str, set[str]]] = []
    required_any = [str(h) for h in rule.get("required_any", ())]
    if required_any:
        req_groups.append((" / ".join(required_any), {header_key(h) for h in required_any}))
    for group in rule.get("required_all_groups", ()):
        items = [str(h) for h in group]
        req_groups.append((" / ".join(items), {header_key(h) for h in items}))

    matched_req: list[str] = []
    missing_req: list[str] = []
    matched_req_set: set[str] = set()
    satisfied = 0
    for label, gkeys in req_groups:
        hits = [col for col, keys in col_keys if keys & gkeys]
        if hits:
            satisfied += 1
            for col in hits:
                if col not in matched_req_set:
                    matched_req_set.add(col)
                    matched_req.append(col)
        else:
            missing_req.append(label)

    req_ratio = (satisfied / len(req_groups)) if req_groups else 1.0
    return matched_req, missing_req, req_ratio


def score_headers(
    columns,
    *,
    config: ClassificationThresholds = CLASSIFICATION_CONFIG,
) -> list[Candidate]:
    """Score uploaded columns against registered domain pack vocabularies. File names are never inspected."""
    # TODO: add value-shape hints (e.g., VIN regex, date/currency patterns) for cryptic headers such as Dialect C.
    col_list = list(columns)
    col_keys = [(col, header_keys(col)) for col in col_list]
    all_keys = set().union(*(keys for _, keys in col_keys)) if col_keys else set()

    scored: list[tuple[float, int, Candidate]] = []
    decl_index = 0
    for pack in ordered_packs():
        sources = pack.load_vocab().get("sources", {})
        for raw_table, rule in sources.items():
            idx = decl_index
            decl_index += 1

            excluded = {header_key(h) for h in rule.get("exclude_if_present", ())}
            if excluded and (all_keys & excluded):
                continue

            id_set = {header_key(h) for h in rule.get("id_headers", ())}
            matched_ids = [col for col, keys in col_keys if keys & id_set]
            if not matched_ids:
                continue

            matched_req, missing_req, req_ratio = evaluate_required_groups(col_keys, rule)
            matched_req_set = set(matched_req)

            matched_id_set = set(matched_ids)
            alias_keys = _supporting_alias_keys(pack, raw_table)
            matched_aliases = [
                col
                for col, keys in col_keys
                if col not in matched_id_set and col not in matched_req_set and (keys & alias_keys)
            ]
            alias_ratio = (
                min(len(matched_aliases), config.alias_saturation_count) / config.alias_saturation_count
                if config.alias_saturation_count > 0
                else 0.0
            )
            score = round(
                config.id_weight + config.required_weight * req_ratio + config.alias_weight * alias_ratio,
                4,
            )
            candidate = Candidate(
                raw_table=raw_table,
                domain=pack.name,
                score=score,
                matched_id_headers=matched_ids,
                matched_required=matched_req,
                matched_alias_headers=matched_aliases,
                missing_required=missing_req,
            )
            scored.append((-score, idx, candidate))

    scored.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in scored]


def classify_columns(
    columns,
    *,
    config: ClassificationThresholds = CLASSIFICATION_CONFIG,
) -> ClassificationOutcome:
    """Return full scored classification verdict and sorted candidates for a table's headers."""
    candidates = score_headers(columns, config=config)
    verdict = verdict_from_candidates(candidates, config=config)
    top = candidates[0] if candidates else None
    suggested = None
    if candidates:
        if verdict == "AMBIGUOUS" and len(candidates) > 1:
            tied = [c.raw_table for c in candidates if (top.score - c.score) < config.detected_min_margin]
            if "raw_customers_sales" in tied:
                suggested = "raw_customers_sales"
        if suggested is None:
            suggested = top.raw_table
    return ClassificationOutcome(
        verdict=verdict,
        detected_raw_table=top.raw_table if top else None,
        detected_domain=top.domain if top else None,
        score=top.score if top else None,
        candidates=candidates,
        suggested_raw_table=suggested,
        missing_required=list(top.missing_required) if top else [],
    )


def frame_from_rows(rows):
    rows = iter(rows)
    header = next(rows, None)
    if not header or not all(isinstance(cell, str) and cell.strip() for cell in header):
        raise HTTPException(422, "The first row must contain nonempty column names.")
    if len(header) > MAX_COLUMNS:
        raise HTTPException(413, "Too many columns in the file.")
    normalized = [column.strip().casefold() for column in header]
    if len(set(normalized)) != len(header):
        raise HTTPException(422, "Duplicate column names are not allowed.")
    values = []
    width = len(header)
    for row in rows:
        if not row:
            continue
        if len(values) >= MAX_ROWS:
            raise HTTPException(413, "Too many rows in the file.")
        if len(row) != width:
            raise HTTPException(422, "A row has a different number of cells than the header.")
        if (len(values) + 1) * width > MAX_CELLS:
            raise HTTPException(413, f"File exceeds the maximum allowed cell count ({MAX_CELLS}).")
        if any(isinstance(value, str) and len(value) > MAX_CELL_CHARS for value in row):
            raise HTTPException(413, "A cell exceeds the allowed length.")
        values.append(row)
    return pd.DataFrame(values, columns=header, dtype=object)


def verify_sheet_bounds(archive, members):
    for entry in members:
        if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", entry.filename):
            continue
        with archive.open(entry) as source:
            for _, node in iterparse(source, events=("end",)):
                kind = node.tag.rsplit("}", 1)[-1]
                if kind == "row" and int(node.get("r", "0")) > MAX_ROWS + 1:
                    raise HTTPException(413, "Spreadsheet row limit exceeded.")
                if kind == "c":
                    ref = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", node.get("r", ""))
                    if ref and (column_index_from_string(ref[1]) > MAX_COLUMNS or int(ref[2]) > MAX_ROWS + 1):
                        raise HTTPException(413, "Spreadsheet cell exceeds allowed dimensions.")
                node.clear()


def _is_blank_csv_row(row: list[str]) -> bool:
    return not row or all(not cell.strip() for cell in row)


def _decode_csv_bytes(content: bytes, filename: str) -> tuple[str, str, list[str]]:
    display_name = os.path.basename(filename) or "upload.csv"
    warnings: list[str] = []
    for encoding in CSV_ENCODINGS:
        try:
            text = content.decode(encoding)
            if encoding != "utf-8-sig":
                warnings.append(f"Decoded {display_name} using {encoding} fallback instead of UTF-8.")
            return text, encoding, warnings
        except UnicodeDecodeError:
            continue
    # latin-1 maps 0x00-0xFF losslessly, so loop always returns above.
    raise HTTPException(422, "Unable to decode CSV file.")


def _detect_csv_delimiter(text: str, filename: str) -> tuple[str, list[str]]:
    display_name = os.path.basename(filename) or "upload.csv"
    sample = text[:MAX_DELIMITER_SAMPLE_CHARS]
    if len(text) > MAX_DELIMITER_SAMPLE_CHARS and "\n" in sample:
        sample = sample.rsplit("\n", 1)[0]

    best_delim = None
    best_score = None
    for delim in CSV_DELIMITERS:
        sample_rows: list[list[str]] = []
        reader = csv.reader(StringIO(sample), delimiter=delim, strict=True)
        try:
            for row in reader:
                if _is_blank_csv_row(row):
                    continue
                sample_rows.append(row)
                if len(sample_rows) >= 50:
                    break
        except csv.Error:
            if not sample_rows:
                continue

        if not sample_rows:
            continue

        header = list(sample_rows[0])
        while len(header) > 1 and not header[-1].strip():
            header.pop()
        width = len(header)
        if width < 2 or not all(cell.strip() for cell in header):
            continue

        data_rows = sample_rows[1:]
        if not data_rows:
            score = (1.0, 1.0, 0.0, min(width, 64), -DELIMITER_PRIORITY[delim])
        else:
            exact = 0
            consistent = 0
            lengths = []
            for row in data_rows:
                trimmed = list(row)
                while len(trimmed) > width and not trimmed[-1].strip():
                    trimmed.pop()
                lengths.append(len(trimmed))
                if len(trimmed) == width:
                    exact += 1
                    consistent += 1
                elif len(trimmed) < width:
                    consistent += 1
            var = pvariance(lengths) if len(lengths) > 1 else 0.0
            score = (
                exact / len(data_rows),
                consistent / len(data_rows),
                -var,
                min(width, 64),
                -DELIMITER_PRIORITY[delim],
            )
        if best_score is None or score > best_score:
            best_score = score
            best_delim = delim

    if best_delim is None:
        raise HTTPException(
            422,
            "Could not detect a supported CSV delimiter (comma, semicolon, pipe, or tab). Fixed-width files are not supported.",
        )

    warnings = []
    if best_delim != ",":
        warnings.append(f"Detected {DELIMITER_NAMES[best_delim]} ({best_delim!r}) delimiter in {display_name}.")
    return best_delim, warnings


def _parse_csv_text(text: str, delimiter: str, filename: str) -> tuple[pd.DataFrame, list[str]]:
    display_name = os.path.basename(filename) or "upload.csv"
    reader = csv.reader(StringIO(text), delimiter=delimiter, strict=True)
    header: list[str] | None = None
    values: list[list[str]] = []
    padded_rows = 0
    trimmed_rows = 0
    bad_long_lines: list[int] = []

    while True:
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            line_no = max(reader.line_num + 1, 1)
            raise HTTPException(422, f"Malformed CSV quoting or syntax on line {line_no}: {exc}") from None

        if _is_blank_csv_row(row):
            continue

        line_no = reader.line_num
        if header is None:
            candidate = list(row)
            header_trimmed = False
            while len(candidate) > 1 and not candidate[-1].strip():
                candidate.pop()
                header_trimmed = True
            if header_trimmed:
                trimmed_rows += 1
            if not candidate or not all(isinstance(cell, str) and cell.strip() for cell in candidate):
                raise HTTPException(422, f"The first row must contain nonempty column names (line {line_no}).")
            if len(candidate) > MAX_COLUMNS:
                raise HTTPException(413, "Too many columns in the file.")
            normalized = [column.strip().casefold() for column in candidate]
            if len(set(normalized)) != len(candidate):
                raise HTTPException(422, f"Duplicate column names are not allowed (line {line_no}).")
            header = candidate
            continue

        width = len(header)
        if len(row) < width:
            row = [*row, *([""] * (width - len(row)))]
            padded_rows += 1
        elif len(row) > width:
            extra = row[width:]
            if all(not cell.strip() for cell in extra):
                row = row[:width]
                trimmed_rows += 1
            else:
                bad_long_lines.append(line_no)
                if len(bad_long_lines) >= 5:
                    break
                continue

        if bad_long_lines:
            continue

        if len(values) >= MAX_ROWS:
            raise HTTPException(413, f"Too many rows in the file (limit {MAX_ROWS}, exceeded at line {line_no}).")
        if (len(values) + 1) * width > MAX_CELLS:
            raise HTTPException(413, f"File exceeds the maximum allowed cell count ({MAX_CELLS}) at line {line_no}.")
        if any(isinstance(value, str) and len(value) > MAX_CELL_CHARS for value in row):
            raise HTTPException(413, f"A cell exceeds the allowed length on line {line_no}.")
        values.append(row)

    if bad_long_lines:
        lines = ", ".join(str(n) for n in bad_long_lines[:5])
        raise HTTPException(422, f"Row has extra non-empty columns beyond the header at line(s): {lines}.")

    if header is None:
        raise HTTPException(422, "The first row must contain nonempty column names.")

    warnings: list[str] = []
    if padded_rows:
        warnings.append(f"Padded {padded_rows} short row(s) with empty values in {display_name}.")
    if trimmed_rows:
        warnings.append(f"Trimmed trailing empty column(s) from {trimmed_rows} row(s) in {display_name}.")
    return pd.DataFrame(values, columns=header, dtype=object), warnings


def parse_upload_with_metadata(content: bytes, filename: str) -> ParsedUpload:
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, "A file exceeds the allowed size.")
    if filename.lower().endswith(".csv"):
        try:
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = content.decode("cp1252")
            if "\x00" in text:
                raise ValueError("Unexpected null byte.")
            try:
                delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;|\t").delimiter
            except csv.Error:
                header = text.splitlines()[0] if text else ""
                delimiter = max(",;|\t", key=lambda candidate: len(
                    next(csv.reader([header], delimiter=candidate), ())
                ))
            return frame_from_rows(csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True))
        except (UnicodeError, csv.Error, ValueError):
            raise HTTPException(422, "Invalid CSV. Use UTF-8 or Windows-1252 text with a header row.") from None
        text, encoding, enc_warnings = _decode_csv_bytes(content, filename)
        delimiter, delim_warnings = _detect_csv_delimiter(text, filename)
        frame, parse_warnings = _parse_csv_text(text, delimiter, filename)
        return ParsedUpload(
            frame=frame,
            encoding=encoding,
            delimiter=delimiter,
            warnings=[*enc_warnings, *delim_warnings, *parse_warnings],
        )
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(415, "Upload a CSV or XLSX file.")
    try:
        buffer = BytesIO(content)
        with ZipFile(buffer) as archive:
            members = archive.infolist()
            total_uncompressed = sum(entry.file_size for entry in members)
            total_compressed = sum(entry.compress_size for entry in members)
            if (len(members) > MAX_XLSX_ENTRIES or len({entry.filename for entry in members}) != len(members)
                    or total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES
                    or any(entry.file_size > MAX_XLSX_ENTRY_BYTES or entry.flag_bits & 1 for entry in members)):
                raise HTTPException(413, "Spreadsheet archive exceeds safe limits.")
            if any(
                (entry.compress_size <= 0 and entry.file_size > 0)
                or (entry.file_size > 1024 * 1024 and (entry.file_size / entry.compress_size) > MAX_XLSX_COMPRESSION_RATIO)
                for entry in members
            ) or (
                total_uncompressed > 1024 * 1024
                and (total_compressed <= 0 or (total_uncompressed / total_compressed) > MAX_XLSX_COMPRESSION_RATIO)
            ):
                raise HTTPException(413, "Spreadsheet archive exceeds safe compression limits.")
            verify_sheet_bounds(archive, members)
        buffer.seek(0)
        workbook = load_workbook(buffer, read_only=True, data_only=False, keep_links=False)
        try:
            if len(workbook.worksheets) != 1:
                raise HTTPException(422, "Upload one worksheet per XLSX file.")
            sheet = workbook.worksheets[0]
            if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > MAX_COLUMNS:
                raise HTTPException(413, "Spreadsheet dimensions exceed safe limits.")
            sheet.reset_dimensions()
            rows = iter(sheet.iter_rows(max_col=MAX_COLUMNS + 1, max_row=MAX_ROWS + 2, values_only=True))
            header = next(rows, ())
            width = len(header)
            while width and header[width - 1] is None:
                width -= 1

            def worksheet_rows():
                yield header[:width]
                for row in rows:
                    if any(value is not None for value in row[width:]):
                        raise HTTPException(422, "Worksheet data extends beyond its declared column names.")
                    if any(value is not None for value in row):
                        yield row[:width]

            return ParsedUpload(frame=frame_from_rows(worksheet_rows()), encoding="xlsx", delimiter=None, warnings=[])
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError, RuntimeError, DefusedXmlException, ParseError):
        raise HTTPException(422, "Invalid XLSX file.") from None


def parse_upload(content, filename):
    return parse_upload_with_metadata(content, filename).frame


def table_for_upload(columns, assigned):
    if assigned and assigned != "auto":
        if assigned not in get_source_targets():
            raise HTTPException(422, "Unknown table assignment.")
        return assigned
    outcome = classify_columns(columns)
    if outcome.verdict != "DETECTED" or outcome.detected_raw_table is None:
        raise HTTPException(422, "Headers are ambiguous or unsupported. Assign a source table explicitly.")
    return outcome.detected_raw_table
