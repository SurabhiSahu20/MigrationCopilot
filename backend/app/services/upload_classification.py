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

from app.services.materializer import SOURCE_TARGETS
from app.services.upload_limits import MAX_CELL_CHARS, MAX_COLUMNS, MAX_FILE_BYTES, MAX_ROWS

# Normalize header spelling only. File names never influence classification.
def header_key(value):
    return re.sub("[^A-Z0-9]", "", str(value).upper())


CUSTOMER_NAMES = {"CUSTNM", "CSTFNAME", "FIRSTNAME", "FULLNM"}
CUSTOMER_IDS = {"CUSTNO", "CUSTOMERID", "SLSCUSTID", "SVCCUSTNO", "ACCTCUSTID"}
RO_IDS = {"RONO", "RONUM", "RONUMBER", "RO"}
VINS = {"VIN", "VINNUMBER", "VINREF", "VHID17"}


def classify_headers(columns):
    fields = {header_key(column) for column in columns}
    candidates = []
    if fields & CUSTOMER_IDS and fields & CUSTOMER_NAMES:
        if "SVCCUSTNO" in fields:
            candidates.append("raw_customers_service")
        elif "ACCTCUSTID" in fields:
            candidates.append("raw_customers_accounting")
        else:
            candidates.append("raw_customers_sales")
    if fields & VINS and fields & {"MODYR", "MODELYEAR", "YR", "VEHMK", "MAKE", "MK", "MILEAGE", "ODOM"}:
        candidates.append("raw_vehicles")
    if fields & RO_IDS and fields & {"STAT", "STATUS", "ROSTAT", "OPNDT", "OPENDATE", "OPENDT"}:
        candidates.append("raw_repair_orders")
    if fields & (RO_IDS | {"RONUMFK"}) and fields & {"LNNO", "LINE", "SEQNO", "LINENUMBER", "OPCD", "OPCODE", "LINEUID"}:
        candidates.append("raw_ro_lines")
    if fields & {"JRNL", "JRNLID", "JOURNALENTRYID"} and fields & {"DEBIT", "DRAMT", "DEBITAMOUNT"} and fields & {
        "CREDIT", "CRAMT", "CREDITAMOUNT",
    }:
        candidates.append("raw_gl_journals")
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
            return frame_from_rows(csv.reader(StringIO(content.decode("utf-8-sig")), strict=True))
        except (UnicodeError, csv.Error):
            raise HTTPException(422, "Invalid UTF-8 CSV.") from None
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
        if assigned not in SOURCE_TARGETS:
            raise HTTPException(422, "Unknown table assignment.")
        return assigned
    candidates = classify_headers(columns)
    if len(candidates) != 1:
        raise HTTPException(422, "Headers are ambiguous or unsupported. Assign a source table explicitly.")
    return candidates[0]
