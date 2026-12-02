import json
import os
import re
import threading
import time
from pathlib import Path

import fitz
from PIL import Image

from .db import DATA_DIR, connect

CLAUSE_RE = re.compile(r"\b(?:clause\s+)?(\d+(?:\.\d+){1,4})\b", re.I)


def clause_of(text: str) -> str | None:
    match = CLAUSE_RE.search(text[:180])
    return match.group(1) if match else None


def chunk_page(page, max_words: int = 150):
    """Keep table rows together and preserve page/block rectangles for highlighting."""
    items = []
    table_rects = []
    try:
        for table in page.find_tables().tables:
            rows = table.extract()
            if not rows:
                continue
            text = "\n".join(" | ".join(str(cell or "").strip() for cell in row) for row in rows)
            if text.strip():
                rect = list(table.bbox)
                table_rects.append(fitz.Rect(rect))
                items.append((rect[1], "table", text, [rect]))
    except Exception:
        pass

    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        groups = []
        lines, rects = [], []
        for line in block.get("lines", []):
            rect = fitz.Rect(line["bbox"])
            if any(rect.intersects(t) and (rect & t).get_area() > rect.get_area() * .55 for t in table_rects):
                continue
            text = "".join(span["text"] for span in line["spans"]).strip()
            if not text:
                continue
            if re.match(r"^(?:Amended\s+)?Clause\s+\d+(?:\.\d+)+\b", text, re.I) and lines:
                groups.append((lines, rects))
                lines, rects = [], []
            lines.append(text)
            rects.append(list(rect))
        if lines:
            groups.append((lines, rects))
        for lines, rects in groups:
            text = re.sub(r"[ \t]+", " ", "\n".join(lines)).strip()
            kind = "clause" if re.match(r"^(?:Amended\s+)?Clause\s+\d+(?:\.\d+)+\b", text, re.I) else "text"
            items.append((rects[0][1], kind, text, rects))
    items.sort(key=lambda x: x[0])

    # PDF writers often split a wrapped clause into a second block. Keep that
    # continuation with the clause and its own highlight rectangles.
    merged = []
    for y, kind, text, rects in items:
        if (kind == "text" and merged and merged[-1][1] == "clause" and
            (not merged[-1][2].rstrip().endswith((".", "!", "?")) or
             text.lower().startswith(("the earlier", "earlier ")))):
            prior = merged.pop()
            merged.append((prior[0], "clause", prior[2] + "\n" + text, prior[3] + rects))
        else:
            merged.append((y, kind, text, rects))
    items = merged

    if not items:
        # OCR only image-only pages. The container includes Tesseract.
        try:
            import pytesseract
            if os.name == "nt":
                candidate = Path(os.getenv("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe"))
                if candidate.exists():
                    pytesseract.pytesseract.tesseract_cmd = str(candidate)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
            lines = {}
            for i, word in enumerate(data["text"]):
                if not word.strip() or int(data["conf"][i]) < 25:
                    continue
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                entry = lines.setdefault(key, [[], []])
                entry[0].append(word)
                entry[1].append([data["left"][i]/2, data["top"][i]/2,
                                 (data["left"][i]+data["width"][i])/2,
                                 (data["top"][i]+data["height"][i])/2])
            for words, rects in lines.values():
                items.append((rects[0][1], "ocr", " ".join(words), rects))
            items.sort(key=lambda x: x[0])
        except Exception as exc:
            raise RuntimeError(f"OCR required but unavailable: {exc}") from exc
    if not items:
        raise RuntimeError(f"No extractable text on page {page.number + 1}")

    result = []
    current_text, current_rects, current_kind = [], [], "text"
    for _, kind, text, rects in items:
        if kind in ("table", "clause"):
            if current_text:
                result.append((current_kind, "\n".join(current_text), current_rects))
                current_text, current_rects = [], []
            result.append((kind, text, rects))
            continue
        if current_text and sum(len(t.split()) for t in current_text) + len(text.split()) > max_words:
            result.append((current_kind, "\n".join(current_text), current_rects))
            current_text, current_rects = [], []
        current_text.append(text)
        current_rects.extend(rects)
        if kind == "ocr":
            current_kind = "ocr"
    if current_text:
        result.append((current_kind, "\n".join(current_text), current_rects))
    return result


def process_document(document_id: int):
    with connect() as db:
        doc = db.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
        if not doc:
            return
        db.execute("UPDATE documents SET status='processing',error=NULL WHERE id=?", (document_id,))
    try:
        path = DATA_DIR / "pdfs" / doc["filename"]
        pdf = fitz.open(path)
        if len(pdf) == 0:
            raise RuntimeError("PDF has no pages")
        chunks = []
        for page_index, page in enumerate(pdf):
            for ordinal, (kind, text, rects) in enumerate(chunk_page(page)):
                chunks.append((document_id, page_index + 1, ordinal, kind,
                               clause_of(text), text, json.dumps(rects)))
        if not chunks:
            raise RuntimeError("PDF produced no searchable passages")
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM chunks WHERE document_id=?", (document_id,))
            db.executemany("""INSERT INTO chunks(document_id,page,ordinal,kind,clause,text,rects_json)
                              VALUES(?,?,?,?,?,?,?)""", chunks)
            # Replacement is atomic. Old text is already inactive from upload time.
            db.execute("UPDATE documents SET status='ready',active=1,page_count=?,error=NULL WHERE id=?",
                       (len(pdf), document_id))
            if doc["replaces_id"]:
                db.execute("UPDATE documents SET active=0 WHERE id=?", (doc["replaces_id"],))
                db.execute("""UPDATE documents SET amends_document_id=?,active=CASE WHEN status='ready' THEN 1 ELSE active END
                              WHERE amends_document_id=? AND doc_type='circular'""",
                           (document_id, doc["replaces_id"]))
        pdf.close()
    except Exception as exc:
        with connect() as db:
            db.execute("UPDATE documents SET status='failed',active=0,error=? WHERE id=?",
                       (str(exc)[:500], document_id))


def worker(stop: threading.Event):
    with connect() as db:
        db.execute("UPDATE documents SET status='queued' WHERE status='processing'")
    while not stop.is_set():
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM documents WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE documents SET status='processing' WHERE id=?", (row["id"],))
        if row:
            process_document(row["id"])
        else:
            stop.wait(1)
