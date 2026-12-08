"""Classify external data by header evidence, with explicit assignment for ambiguity."""

import csv
from io import BytesIO, StringIO
import re
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string
from defusedxml.ElementTree import iterparse
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError
from openpyxl.utils.exceptions import InvalidFileException

from app.domains import ordered_packs
from app.services.materializer import get_source_targets
from app.services.upload_limits import MAX_CELL_CHARS, MAX_COLUMNS, MAX_FILE_BYTES, MAX_ROWS

# Normalize header spelling only. File names never influence classification.
def header_key(value):
    return re.sub("[^A-Z0-9]", "", str(value).upper())


def _matches_source_vocab(fields: set[str], rule: dict) -> bool:
    id_headers = {header_key(h) for h in rule.get("id_headers", ())}
    if id_headers and not (fields & id_headers):
        return False
    required_any = {header_key(h) for h in rule.get("required_any", ())}
    if required_any and not (fields & required_any):
        return False
    for group in rule.get("required_all_groups", ()):
        if not (fields & {header_key(h) for h in group}):
            return False
    excluded = {header_key(h) for h in rule.get("exclude_if_present", ())}
    if excluded and (fields & excluded):
        return False
    return True


def classify_headers(columns):
    fields = {header_key(column) for column in columns}
    candidates = []
    for pack in ordered_packs():
        sources = pack.load_vocab().get("sources", {})
        for raw_table, rule in sources.items():
            if _matches_source_vocab(fields, rule):
                candidates.append(raw_table)
    return candidates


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
    for row in rows:
        if not row:
            continue
        if len(values) >= MAX_ROWS:
            raise HTTPException(413, "Too many rows in the file.")
        if len(row) != len(header):
            raise HTTPException(422, "A row has a different number of cells than the header.")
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


def parse_upload(content, filename):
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
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(415, "Upload a CSV or XLSX file.")
    try:
        buffer = BytesIO(content)
        with ZipFile(buffer) as archive:
            members = archive.infolist()
            if (len(members) > 256 or len({entry.filename for entry in members}) != len(members)
                    or sum(entry.file_size for entry in members) > 32 * 1024 * 1024
                    or any(entry.file_size > 8 * 1024 * 1024 or entry.flag_bits & 1 for entry in members)):
                raise HTTPException(413, "Spreadsheet archive exceeds safe limits.")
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

            return frame_from_rows(worksheet_rows())
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError, RuntimeError, DefusedXmlException, ParseError):
        raise HTTPException(422, "Invalid XLSX file.") from None


def table_for_upload(columns, assigned):
    if assigned and assigned != "auto":
        if assigned not in get_source_targets():
            raise HTTPException(422, "Unknown table assignment.")
        return assigned
    candidates = classify_headers(columns)
    if len(candidates) != 1:
        raise HTTPException(422, "Headers are ambiguous or unsupported. Assign a source table explicitly.")
    return candidates[0]
