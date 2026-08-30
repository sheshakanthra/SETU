import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Response
from fpdf import FPDF
from sqlalchemy import text as sqltext

import audit
from db import engine

router = APIRouter()

COLUMNS = ["camera_name", "location", "plate_text", "plate_conf", "vehicle_class", "ts_first", "ts_last", "frames_voted"]
HEADERS = ["Camera", "Location", "Plate", "Conf", "Class", "First Seen", "Last Seen", "Frames"]


def _fetch_rows(camera_id: int | None, since: str | None, until: str | None):
    where = []
    params: dict = {}
    if camera_id is not None:
        where.append("ve.camera_id = :camera_id")
        params["camera_id"] = camera_id
    if since:
        where.append("ve.ts_first >= :since")
        params["since"] = since
    if until:
        where.append("ve.ts_first <= :until")
        params["until"] = until

    sql = """
        SELECT c.name AS camera_name, c.location_raw AS location, ve.plate_text, ve.plate_conf,
               ve.vehicle_class, ve.ts_first, ve.ts_last, ve.frames_voted
        FROM vehicle_event ve
        JOIN camera c ON c.id = ve.camera_id
    """
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ve.ts_first DESC"

    with engine.connect() as conn:
        return conn.execute(sqltext(sql), params).fetchall()


@router.get("/report.csv")
def report_csv(camera_id: int | None = None, since: str | None = None, until: str | None = None):
    rows = _fetch_rows(camera_id, since, until)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    for r in rows:
        writer.writerow(
            [r.camera_name, r.location, r.plate_text, r.plate_conf, r.vehicle_class, r.ts_first, r.ts_last, r.frames_voted]
        )

    audit.log_action("report_export", {"format": "csv", "row_count": len(rows), "camera_id": camera_id})

    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=setu_detection_report.csv"},
    )


@router.get("/report.pdf")
def report_pdf(camera_id: int | None = None, since: str | None = None, until: str | None = None):
    rows = _fetch_rows(camera_id, since, until)

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "SETU Detection Report", ln=1)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Generated: {datetime.now(timezone.utc).isoformat()}", ln=1)
    pdf.cell(0, 6, f"Total rows: {len(rows)}", ln=1)
    pdf.ln(4)

    col_widths = [32, 45, 25, 15, 22, 40, 40, 18]

    def draw_header():
        pdf.set_font("Helvetica", "B", 9)
        for w, h in zip(col_widths, HEADERS):
            pdf.cell(w, 7, h, border=1)
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)

    draw_header()
    for r in rows:
        if pdf.get_y() > 190:
            pdf.add_page()
            draw_header()
        values = [
            r.camera_name or "",
            r.location or "",
            r.plate_text or "",
            f"{r.plate_conf:.2f}" if r.plate_conf is not None else "",
            r.vehicle_class or "",
            r.ts_first.strftime("%Y-%m-%d %H:%M:%S") if r.ts_first else "",
            r.ts_last.strftime("%Y-%m-%d %H:%M:%S") if r.ts_last else "",
            str(r.frames_voted) if r.frames_voted is not None else "",
        ]
        for w, v in zip(col_widths, values):
            text = str(v)
            max_chars = int(w / 1.8)
            if len(text) > max_chars:
                text = text[: max_chars - 1] + "…"
            pdf.cell(w, 6, text, border=1)
        pdf.ln()

    pdf_bytes = bytes(pdf.output())

    audit.log_action("report_export", {"format": "pdf", "row_count": len(rows), "camera_id": camera_id})

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=setu_detection_report.pdf"},
    )
