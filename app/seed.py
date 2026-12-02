"""Fictional project documents, generated for the self-contained demo."""
from io import BytesIO
from pathlib import Path

import fitz
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Table, TableStyle
from reportlab.pdfgen import canvas

from .db import DATA_DIR, connect

SPECS = [
    {"key": "contract", "title": "Contract Conditions", "type": "contract", "issue": "2025-01-01", "effective": "2025-01-01", "package": "all",
     "pages": [["Clause 13.3. An engineer must issue an interim payment certificate within 21 days of receiving a complete monthly statement.",
                "Clause 14.1. The contractor must submit a monthly progress statement by the fifth day of the following month."],
               ["Clause 8.2. The contractor must give seven calendar days notice before starting a new work activity.",
                "Clause 20.1. A claim notice must be submitted within 28 days of the event."],
               ["Clause 4.12.3. Unexpected ground conditions must be reported to the engineer within 48 hours.",
                "Clause 3.5. The engineer records a written determination after consulting both parties."]]},
    {"key": "spec", "title": "Technical Specification", "type": "specification", "issue": "2025-01-02", "effective": "2025-01-02", "package": "all",
     "pages": [["Clause 401.2. GSB material must have a soaked CBR of at least 30 percent.",
                "Clause 401.5. The GSB compacted thickness must not exceed 200 mm per layer."],
               ["Clause 505.3. WMM compaction must reach at least 98 percent of maximum dry density.",
                "Clause 505.6. WMM laying must stop when rain makes the mix visibly wet."],
               ["Clause 507.4. DBM binder content must be 4.0 to 5.5 percent by mass of total mix.",
                "Clause 509.2. BC surface evenness is checked with a 3 m straightedge."]]},
    {"key": "quality", "title": "Quality Manual", "type": "manual", "issue": "2025-01-03", "effective": "2025-01-03", "package": "all",
     "pages": [["Table Q1. Field test frequency by pavement layer.",
                ["Layer", "Test", "Frequency", "Acceptance"],
                ["GSB", "gradation", "one per 400 m3", "within grading envelope"],
                ["WMM", "density", "one per 500 m2", "98 percent MDD"],
                ["DBM", "core density", "one per 1000 m2", "92 percent Gmm"]],
               ["Table Q2. Site records and hold points.",
                ["Layer", "Record", "Hold point", "Release"],
                ["Embankment", "field density sheet", "before subgrade", "engineer signature"],
                ["Subgrade", "level sheet", "before GSB", "engineer signature"],
                ["BC", "temperature log", "before opening", "engineer signature"]]],
     "tables": True},
    {"key": "circular_wmm", "title": "Circular 06 - WMM Density", "type": "circular", "issue": "2025-04-15", "effective": "2025-05-01", "package": "all", "amends": ("spec", "505.3"),
     "pages": [["Circular 06 amends Technical Specification clause 505.3 effective 1 May 2025.",
                "Amended clause 505.3. WMM compaction must reach at least 99 percent of maximum dry density. The earlier 98 percent threshold is superseded."]]},
    {"key": "circular_gsb", "title": "Circular 07 - GSB Thickness", "type": "circular", "issue": "2025-06-01", "effective": "2025-06-10", "package": "all", "amends": ("spec", "401.5"),
     "pages": [["Circular 07 amends Technical Specification clause 401.5 effective 10 June 2025.",
                "Amended clause 401.5. The GSB compacted thickness must not exceed 150 mm per layer. The earlier 200 mm limit is superseded."]]},
    {"key": "minutes_pkg1", "title": "PKG-1 Meeting Minutes 12", "type": "minutes", "issue": "2025-07-12", "effective": "2025-07-12", "package": "PKG-1",
     "pages": [["PKG-1 Meeting Minutes 12. The PKG-1 drainage drawing revision D4 is due on 25 July 2025.",
                "The PKG-1 utility relocation at chainage 12+300 is assigned to the client team."]]},
    {"key": "minutes_pkg2", "title": "PKG-2 Meeting Minutes 18", "type": "minutes", "issue": "2025-07-18", "effective": "2025-07-18", "package": "PKG-2",
     "pages": [["PKG-2 Meeting Minutes 18. The PKG-2 bridge bearing supplier is Northbank Steel.",
                "The PKG-2 pier P4 inspection is scheduled for 29 July 2025."]]},
    {"key": "scanned", "title": "Scanned Site Safety Memo", "type": "memo", "issue": "2025-08-01", "effective": "2025-08-01", "package": "all", "scanned": True,
     "pages": [["Scanned safety memo. Night paving requires two illuminated flagmen at each live traffic diversion.",
                "The night shift supervisor must check reflective barricades before paving starts."]]},
]


def _make_pdf(path: Path, spec: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    if spec.get("scanned"):
        image = Image.new("RGB", (1654, 2339), "white")
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.truetype("arial.ttf", 42)
        except OSError:
            font = ImageFont.truetype("DejaVuSans.ttf", 42)
        draw.text((125, 140), spec["title"], font=font, fill="black")
        for i, line in enumerate(spec["pages"][0]):
            # Line lengths stay within the A4 image for reliable OCR.
            words, wrapped, current = line.split(), [], ""
            for word in words:
                if len(current + " " + word) > 65:
                    wrapped.append(current)
                    current = word
                else:
                    current = (current + " " + word).strip()
            wrapped.append(current)
            for j, part in enumerate(wrapped):
                draw.text((125, 320 + i*240 + j*65), part, font=font, fill="black")
        stream = BytesIO()
        image.save(stream, format="PNG")
        doc = fitz.open()
        page = doc.new_page(width=A4[0], height=A4[1])
        page.insert_image(page.rect, stream=stream.getvalue())
        doc.save(path)
        doc.close()
        return
    pdf = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    for page_no, lines in enumerate(spec["pages"], 1):
        pdf.setFont("Helvetica-Bold", 17)
        pdf.drawString(52, height-65, spec["title"])
        pdf.setFont("Helvetica", 10)
        pdf.drawString(52, height-85, f"Fictional road project  |  Page {page_no}")
        y = height-135
        if spec.get("tables"):
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(52, y, lines[0])
            table = Table(lines[1:], colWidths=[90, 120, 130, 170])
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), .7, colors.HexColor("#8299a4")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dceef2")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 11),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
            ]))
            tw, th = table.wrap(0, 0)
            table.drawOn(pdf, 52, y-35-th)
        else:
            for line in lines:
                pdf.setFont("Helvetica", 11)
                words = line.split()
                while words:
                    row = ""
                    while words and pdf.stringWidth((row + " " + words[0]).strip(), "Helvetica", 11) < width-110:
                        row = (row + " " + words.pop(0)).strip()
                    pdf.drawString(52, y, row)
                    y -= 18
                y -= 38
        pdf.showPage()
    pdf.save()


def seed_sample():
    with connect() as db:
        existing = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        if existing:
            return
        ids = {}
        for spec in SPECS:
            filename = f"sample-{spec['key']}.pdf"
            _make_pdf(DATA_DIR / "pdfs" / filename, spec)
            amend = spec.get("amends")
            cur = db.execute("""INSERT INTO documents(title,filename,doc_type,issue_date,effective_date,package,
                                amends_document_id,amends_clause,status,active)
                                VALUES(?,?,?,?,?,?,?,?, 'queued',0)""",
                             (spec["title"], filename, spec["type"], spec["issue"], spec["effective"],
                              spec["package"], ids[amend[0]] if amend else None, amend[1] if amend else None))
            ids[spec["key"]] = cur.lastrowid
