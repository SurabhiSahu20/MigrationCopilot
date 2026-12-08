"""Tests for real-world CSV encoding, delimiter detection, ragged rows, and warnings."""

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.duckdb_manager import close_workspace_db
from app.main import app
from app.services.upload_classification import classify_columns, parse_upload_with_metadata


def _login_specialist(client: TestClient) -> None:
    res = client.post(
        "/api/auth/login",
        json={"role": "specialist", "password": settings.DEMO_SPECIALIST_PASSWORD},
    )
    assert res.status_code == 200, res.text
    client.headers["X-CSRF-Token"] = res.headers["X-CSRF-Token"]


def test_cp1252_and_latin1_encoding_fallback_and_classification():
    # Spanish names in cp1252: PEÑA, MUÑOZ, JOSÉ
    csv_text = (
        "SLS_CUST_ID,CST_FNAME,CST_LNAME,EMAIL\n"
        "S-1,JOSÉ,PEÑA,jose@example.com\n"
        "S-2,MARIA,MUÑOZ,maria@example.com\n"
    )
    parsed = parse_upload_with_metadata(csv_text.encode("cp1252"), "legacy_customers.csv")
    assert parsed.encoding == "cp1252"
    assert list(parsed.frame["CST_FNAME"]) == ["JOSÉ", "MARIA"]
    assert list(parsed.frame["CST_LNAME"]) == ["PEÑA", "MUÑOZ"]
    assert any("cp1252" in w for w in parsed.warnings)
    assert classify_columns(parsed.frame.columns).detected_raw_table == "raw_customers_sales"

    # Byte 0x81 is undefined in cp1252 and invalid in utf-8 -> latin-1 fallback
    latin1_bytes = b"SLS_CUST_ID,CST_FNAME,EMAIL\nS-3,A\x81B,a@example.com\n"
    latin_parsed = parse_upload_with_metadata(latin1_bytes, "latin.csv")
    assert latin_parsed.encoding == "latin-1"
    assert latin_parsed.frame.iloc[0]["CST_FNAME"] == "A\x81B"
    assert any("latin-1" in w for w in latin_parsed.warnings)
    assert classify_columns(latin_parsed.frame.columns).detected_raw_table == "raw_customers_sales"


@pytest.mark.parametrize(
    ("delim", "delim_label"),
    [(";", "semicolon"), ("|", "pipe"), ("\t", "tab")],
)
def test_delimiter_detection_and_header_classification(delim, delim_label):
    rows = [
        ["RO_NUM", "CUST_REF", "VIN_REF", "RO_STAT", "RO_AMT_TOT"],
        ["RO-1", "C-1", "1HGCM82633A004352", "OPEN", "100.00"],
        ["RO-2", "C-2", "1FTFW1ET5DFC10312", "CLOSED", "250.00"],
    ]
    payload = "\n".join(delim.join(r) for r in rows).encode("utf-8")
    parsed = parse_upload_with_metadata(payload, "repair_orders.csv")
    assert parsed.delimiter == delim
    assert any(delim_label in w for w in parsed.warnings)
    assert classify_columns(parsed.frame.columns).detected_raw_table == "raw_repair_orders"
    assert len(parsed.frame) == 2


def test_fixed_width_rejected_clearly():
    fixed = (
        "CUST_ID   FIRST_NAME   LAST_NAME   BALANCE_DUE\n"
        "C001      JANE         DOE         100.00     \n"
        "C002      JOHN         SMITH       200.00     \n"
    ).encode("utf-8")
    with pytest.raises(HTTPException) as exc:
        parse_upload_with_metadata(fixed, "fixed.csv")
    assert exc.value.status_code == 422
    assert "fixed-width" in exc.value.detail.lower()


def test_ragged_rows_trailing_delimiter_short_rows_blank_lines_and_long_rows():
    # Leading blank line, blank middle line, short row, trailing delimiter row
    ragged_ok = (
        "\n"
        "SLS_CUST_ID;CST_FNAME;CST_LNAME;EMAIL\n"
        "\n"
        "S-1;Alice;Smith\n"            # short row (missing EMAIL) -> padded with ""
        "S-2;Bob;Jones;bob@ex.com;\n"  # trailing empty cell -> trimmed
        "   ;   ;   ;   \n"            # whitespace blank line -> skipped
        "S-3;Cara;Ng;cara@ex.com\n"
    ).encode("utf-8")
    parsed = parse_upload_with_metadata(ragged_ok, "ragged.csv")
    assert parsed.delimiter == ";"
    assert len(parsed.frame) == 3
    assert parsed.frame.iloc[0]["EMAIL"] == ""
    assert parsed.frame.iloc[1]["EMAIL"] == "bob@ex.com"
    assert classify_columns(parsed.frame.columns).detected_raw_table == "raw_customers_sales"
    assert any("Padded 1 short row" in w for w in parsed.warnings)
    assert any("Trimmed trailing empty column(s) from 1 row" in w for w in parsed.warnings)

    # Bad long rows (>5 offending lines): report first 5 offending line numbers
    bad = "\n".join(
        [
            "SLS_CUST_ID,CST_FNAME,EMAIL",
            "S-1,Ok,ok@ex.com",
            "S-2,Bad,bad2@ex.com,EXTRA2",   # line 3
            "S-3,Bad,bad3@ex.com,EXTRA3",   # line 4
            "S-4,Ok,ok4@ex.com",
            "S-5,Bad,bad5@ex.com,EXTRA5",   # line 6
            "S-6,Bad,bad6@ex.com,EXTRA6",   # line 7
            "S-7,Bad,bad7@ex.com,EXTRA7",   # line 8
            "S-8,Bad,bad8@ex.com,EXTRA8",   # line 9 (should not appear)
        ]
    ).encode("utf-8")
    with pytest.raises(HTTPException) as exc:
        parse_upload_with_metadata(bad, "bad_long.csv")
    assert exc.value.status_code == 422
    assert "3, 4, 6, 7, 8" in exc.value.detail
    assert "9" not in exc.value.detail


def test_duplicate_columns_and_strict_quoting_error_include_line_numbers():
    dup = b"VIN,MK,vin\n1HGCM82633A004352,Honda,dup\n"
    with pytest.raises(HTTPException) as exc_dup:
        parse_upload_with_metadata(dup, "dup.csv")
    assert exc_dup.value.status_code == 422

    bad_quote = b'VIN,MK\n"1HGCM82633A004352,Honda\n'
    with pytest.raises(HTTPException) as exc_quote:
        parse_upload_with_metadata(bad_quote, "quote.csv")
    assert exc_quote.value.status_code == 422
    assert "line" in exc_quote.value.detail.lower()


def test_upload_endpoint_returns_normalization_warnings():
    csv_bytes = (
        "VH_ID_17;MOD_YR;MAKE;CUST_NM\n"
        "1HGCM82633A004352;2021;Honda\n"        # short row
        "1FTFW1ET5DFC10312;2022;Ford;JOSÉ PEÑA;\n"  # trailing delimiter + cp1252
    ).encode("cp1252")
    with TestClient(app) as client:
        _login_specialist(client)
        res = client.post(
            "/api/upload/files",
            files={"files": ("vehicles.csv", csv_bytes, "text/csv")},
            data={"assignments": ["raw_vehicles"]},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        try:
            assert len(body["warnings"]) == 4
            assert any("cp1252" in w for w in body["warnings"])
            assert any("semicolon" in w for w in body["warnings"])
            assert any("Padded 1 short row" in w for w in body["warnings"])
            assert any("Trimmed trailing empty" in w for w in body["warnings"])
        finally:
            close_workspace_db(body["migration_id"])
