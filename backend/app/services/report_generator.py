"""Produce the STAR bundle and its signed before-and-after report."""

import csv
import hashlib
import json
from io import BytesIO, StringIO
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from cryptography.exceptions import InvalidSignature
from app.services.domain_signoff import (
    active_domain_signoffs,
    canonical_json,
    compute_domain_manifest_sha256,
    cross_domain_report_section,
    domain_report_section,
)
from app.services.export_crypto import signing_key, verification_key
from app.services.materializer import get_decimal_fields, get_money_fields, quote_identifier
from app.services.reconciliation import active_packs, get_export_columns, records
from app.services.reviewer_assist import reconciliation_narrative
from app.services.operational_metrics import workflow_metrics

REPORT_JSON = "reconciliation_report.json"
REPORT_PDF = "reconciliation_report.pdf"
SIGNED_SECTIONS = (
    "control_totals",
    "merge_lineage",
    "quarantined_fields_and_exceptions",
    "domains",
    "cross_domain",
)
ATTESTATION = "I certify all financial exceptions have been reviewed."


def manifest_hash(csv_files, report):
    digest = hashlib.sha256()
    for name in sorted(csv_files):
        digest.update(name.encode("utf-8") + b"\n")
        digest.update(csv_files[name])
    digest.update(canonical_json({key: report[key] for key in SIGNED_SECTIONS}))
    return digest.hexdigest()


def _valid_domain_sections(report: dict) -> bool:
    domains = report.get("domains")
    cross_domain = report.get("cross_domain")
    if not isinstance(domains, dict) or not isinstance(cross_domain, dict):
        return False
    if not {"findings", "decisions"} <= set(cross_domain):
        return False
    for section in domains.values():
        if not isinstance(section, dict):
            return False
        if not {"control_totals", "record_counts", "findings_summary", "decisions", "signoff"} <= set(section):
            return False
        stamp = section.get("signoff")
        if not isinstance(stamp, dict):
            return False
        if not {"domain_manifest_sha256", "signed_by_user", "signed_by_role", "signed_at_utc"} <= set(stamp):
            return False
        if compute_domain_manifest_sha256(section) != stamp["domain_manifest_sha256"]:
            return False
    return True


def verify_bundle(archive, public_key):
    allowed = {f"star_package/{table}.csv" for table in get_export_columns()}
    with ZipFile(archive) as bundle:
        names = bundle.namelist()
        if len(names) != len(set(names)):
            return False
        name_set = set(names)
        if not {REPORT_JSON, REPORT_PDF} <= name_set:
            return False
        csv_members = name_set - {REPORT_JSON, REPORT_PDF}
        if not csv_members or not (csv_members <= allowed):
            return False
        csv_files = {name.rsplit("/", 1)[-1]: bundle.read(name) for name in csv_members}
        report = json.loads(bundle.read(REPORT_JSON))
        if not all(key in report for key in SIGNED_SECTIONS) or not _valid_domain_sections(report):
            return False
        stamp = report["signoff"]
        digest = manifest_hash(csv_files, report)
        pdf_hash = hashlib.sha256(bundle.read(REPORT_PDF)).hexdigest()
        identity = report["quarantined_fields_and_exceptions"]["release_attestation"]
        if (stamp.get("signature_algorithm") != "ed25519"
                or not all(stamp.get(key) == value for key, value in identity.items())
                or digest != stamp["manifest_sha256"] or pdf_hash != stamp["pdf_sha256"]):
            return False
        try:
            key = verification_key(public_key)
            key.verify(bytes.fromhex(stamp["signature_hex"]), digest.encode("ascii"))
            key.verify(bytes.fromhex(stamp["pdf_signature_hex"]), f"pdf:{digest}:{pdf_hash}".encode("ascii"))
            return True
        except (InvalidSignature, ValueError):
            return False


UNESCAPED_COLUMNS = get_money_fields() | {"calculated_line_sum", "total_debits", "total_credits"}


def spreadsheet_safe(column, value):
    unescaped = get_decimal_fields() | {"calculated_line_sum", "total_debits", "total_credits"}
    if column in unescaped or not isinstance(value, str):
        return value
    if value.startswith(("\t", "\n", "\r")) or value.lstrip("\ufeff \t\r\n\f\v").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def report_sections(conn, migration_id, reconciliation, *, include_custom_values=False):
    quarantine = records(conn, """
        SELECT legacy_table, legacy_column, reason, sample_pattern, null_rate, resolution_status, resolved_target
        FROM quarantined_columns WHERE migration_id = ? ORDER BY legacy_table, legacy_column
    """, [migration_id])
    for column in quarantine:
        column["fill_rate"] = round(1 - column.pop("null_rate"), 4)
        if include_custom_values and column["resolution_status"] == "MAPPED_CUSTOM":
            raw_table = quote_identifier(column["legacy_table"])
            raw_column = quote_identifier(column["legacy_column"])
            column["custom_values"] = records(conn, f"""
                SELECT _raw_row_num AS source_row, {raw_column} AS value
                FROM {raw_table} ORDER BY rowid
            """)
    signoffs = active_domain_signoffs(conn, migration_id)
    domains_payload = {
        pack.name: domain_report_section(conn, migration_id, pack, reconciliation, signoff=signoffs.get(pack.name))
        for pack in active_packs(conn, migration_id)
    }
    return {
        "control_totals": reconciliation.summary(),
        "merge_lineage": records(conn, """
            SELECT unified_customer_id, legacy_source_table, legacy_customer_id,
                   match_score, status, approved_by
            FROM merge_lineage ORDER BY unified_customer_id, legacy_source_table, legacy_customer_id
        """),
        "quarantined_fields_and_exceptions": {
            "quarantined_fields": quarantine,
            "narrative": reconciliation_narrative(reconciliation),
            "workflow_metrics": workflow_metrics(conn, migration_id),
            "decisions": records(conn, """
                SELECT record_ref, entity_table, rule_id, tier, status, decision_note, reviewer_role, decided_at
                FROM review_queue WHERE migration_id = ? ORDER BY tier DESC, record_ref, rule_id, review_id
            """, [migration_id]),
            "ledger": records(conn, """
                SELECT entity_table, record_ref, tier, action, legacy_amount, verified_amount, variance_amount, actor, superseded, logged_at
                FROM reconciliation_ledger WHERE migration_id = ? ORDER BY logged_at, ledger_id
            """, [migration_id]),
            "money_adjustments": records(conn, """
                SELECT l.entity_table, l.record_ref, a.money_field, a.amount, l.superseded
                FROM reconciliation_adjustments a JOIN reconciliation_ledger l USING (ledger_id)
                WHERE l.migration_id = ? ORDER BY l.entity_table, l.record_ref, a.money_field, l.ledger_id
            """, [migration_id]),
            "financial_exclusions": reconciliation.exclusions,
            "void_order_count": conn.execute("""
                SELECT COUNT(*) FROM reconciliation_ledger
                WHERE migration_id = ? AND NOT superseded AND action = 'VOID_EXCLUDED_FROM_REVENUE'
            """, [migration_id]).fetchone()[0],
        },
        "domains": domains_payload,
        "cross_domain": cross_domain_report_section(conn, migration_id),
    }


def create_bundle(report, package, private_seed):
    key = signing_key(private_seed)
    csv_files = {}
    for table, (columns, rows) in package.items():
        output = StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows({col: spreadsheet_safe(col, value) for col, value in row.items()} for row in rows.values())
        csv_files[f"{table}.csv"] = output.getvalue().encode("utf-8")

    stamp = report["signoff"]
    digest = manifest_hash(csv_files, report)
    stamp["manifest_sha256"] = digest
    stamp["signature_hex"] = key.sign(digest.encode("ascii")).hex()
    pdf = render_pdf(report)
    pdf_digest = hashlib.sha256(pdf).hexdigest()
    stamp["pdf_sha256"] = pdf_digest
    stamp["pdf_signature_hex"] = key.sign(f"pdf:{digest}:{pdf_digest}".encode("ascii")).hex()

    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
        for name in sorted(csv_files):
            bundle.writestr(f"star_package/{name}", csv_files[name])
        bundle.writestr(REPORT_JSON, canonical_json(report))
        bundle.writestr(REPORT_PDF, pdf)
    return archive.getvalue()


def render_pdf(report):
    output = BytesIO()
    styles = getSampleStyleSheet()
    styles["BodyText"].fontSize = 9
    styles["BodyText"].leading = 12
    styles["Heading2"].textColor = colors.HexColor("#0F766E")
    styles["Title"].textColor = colors.HexColor("#111C33")
    doc = SimpleDocTemplate(output, pagesize=letter, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=38,
                            title="Migration Copilot Reconciliation Report")
    numeric = ParagraphStyle("ReconciliationAmount", parent=styles["BodyText"], alignment=TA_RIGHT)
    story = [Paragraph("Before &amp; After Reconciliation Report", styles["Title"])]
    totals = report["control_totals"]
    stamp = report["signoff"]
    story.append(Paragraph(f'Migration {escape(stamp["migration_id"])}', styles["BodyText"]))

    def section(title, headings, rows, widths, numeric_columns=()):
        heading = Paragraph(title, styles["Heading2"])
        if not rows:
            story.extend([heading, Paragraph("No entries.", styles["BodyText"])])
            return
        content = [[heading] + [""] * (len(headings) - 1)]
        content.extend([
            [Paragraph(escape(str(value if value is not None else "")),
                       numeric if index in numeric_columns else styles["BodyText"])
             for index, value in enumerate(row)]
            for row in [headings, *rows]
        ])
        table = LongTable(content, colWidths=widths, repeatRows=2)
        table.setStyle(TableStyle([
            ("SPAN", (0, 0), (-1, 0)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#D5F3EE")),
            ("ROWBACKGROUNDS", (0, 2), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
            ("LINEBELOW", (0, 1), (-1, 1), 0.5, colors.HexColor("#0F766E")),
        ]))
        story.extend([table, Spacer(1, 9)])

    section("1. Control totals", ["Protected field", "Legacy", "Verified", "Adjustments", "Excluded", "Variance"],
            [[row[key] for key in ("field", "legacy_total", "verified_total", "approved_adjustments",
                                  "explicitly_excluded_dollars", "unexplained_dollars")]
             for row in totals["control_totals"]], [117, 86, 86, 81, 86, 80], numeric_columns=(1, 2, 3, 4, 5))
    story.append(Paragraph(escape(report["quarantined_fields_and_exceptions"]["narrative"]), styles["BodyText"]))
    section("2. Duplicate merge lineage", ["Unified customer", "Source", "Legacy ID", "Score", "Disposition"],
            [[r[k] for k in ("unified_customer_id", "legacy_source_table", "legacy_customer_id", "match_score", "status")]
             for r in report["merge_lineage"] if r["match_score"] != 100.0 or r["approved_by"] != "SYSTEM"],
            [105, 166, 75, 55, 135])
    exceptions = report["quarantined_fields_and_exceptions"]
    section("3. Quarantined fields and exceptions", ["Source", "Field", "Fill rate", "Disposition"],
            [[r["legacy_table"], r["legacy_column"], f'{r["fill_rate"]:.1%}',
              f'Custom column: {r["resolved_target"]}' if r["resolution_status"] == "MAPPED_CUSTOM" else r["resolution_status"]]
             for r in exceptions["quarantined_fields"]], [135, 138, 75, 188])
    story.append(Paragraph(f'VOID orders excluded from revenue: {exceptions["void_order_count"]}', styles["BodyText"]))
    story.append(Paragraph(
        f'Financial exclusions documented in the signed JSON: {len(exceptions["financial_exclusions"])}',
        styles["BodyText"]))
    section("Controller review", ["Record", "Rule", "State", "Decision note"],
            [[r[k] for k in ("record_ref", "rule_id", "status", "decision_note")] for r in exceptions["decisions"]],
            [125, 105, 79, 227])
    domain_rows = [
        [
            dom,
            sec.get("record_counts", {}).get("total_source_rows", 0),
            sec.get("record_counts", {}).get("total_target_rows", 0),
            sec.get("unexplained_dollars", "0.00"),
            f'{(sec.get("signoff") or {}).get("signed_by_user", "UNSIGNED")} ({(sec.get("signoff") or {}).get("signed_by_role", "-")})',
            (sec.get("signoff") or {}).get("signed_at_utc", "-"),
        ]
        for dom, sec in report.get("domains", {}).items()
    ]
    section("Domain sign-offs", ["Domain", "Source rows", "Target rows", "Unexplained", "Signed by", "Signed at"],
            domain_rows, [90, 62, 62, 74, 118, 130], numeric_columns=(1, 2, 3))
    cross_rows = [
        [r[k] for k in ("rule_id", "severity", "tier", "entity_table", "record_ref", "delta_amount")]
        for r in report.get("cross_domain", {}).get("findings", [])
    ]
    section("Cross-domain checks", ["Rule", "Severity", "Tier", "Entity", "Record", "Delta"],
            cross_rows, [86, 66, 36, 102, 166, 80], numeric_columns=(2, 5))
    section("4. Controller signed and verified", ["Attestation", "Value"], [
        ["Signed by", f'{stamp["controller_name"]} ({stamp["signed_by_user"]}, {stamp["signed_by_role"]})'],
        ["Signed at (UTC)", stamp["signed_at_utc"]],
        ["Attestation", stamp["attestation_text"]],
        ["Manifest SHA-256", stamp["manifest_sha256"]],
        ["Ed25519 signature", stamp["signature_hex"]],
    ], [140, 396])

    def page_number(canvas, document):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawRightString(576, 20, f"Migration Copilot  |  {document.page}")

    doc.build(story, onFirstPage=page_number, onLaterPages=page_number)
    return output.getvalue()
