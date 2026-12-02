import hashlib
import json
import os
import re
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitz
from fastapi import Cookie, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import DATA_DIR, connect, init_db, password_ok
from .indexer import worker
from .retrieval import access_sql, answer
from .seed import seed_sample

HERE = Path(__file__).parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_sample()
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=3)


app = FastAPI(title="Project Document Assistant", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.get("/health")
def health():
    with connect() as db:
        db.execute("SELECT 1").fetchone()
    return {"ok": True}


def current_user(session: str | None):
    if not session:
        raise HTTPException(401, "Sign in required")
    token_hash = hashlib.sha256(session.encode()).hexdigest()
    with connect() as db:
        row = db.execute("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                            WHERE s.token_hash=? AND s.expires_at>?""",
                         (token_hash, datetime.now(timezone.utc).isoformat())).fetchone()
        if not row:
            raise HTTPException(401, "Session expired")
        user = dict(row)
        user.pop("password_hash")
        user["packages"] = [x[0] for x in db.execute("SELECT package FROM user_packages WHERE user_id=?", (user["id"],))]
        return user


def require_admin(user):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required")


def permitted_document(db, user, doc_id: int):
    row = db.execute("SELECT * FROM documents WHERE id=? AND active=1 AND status='ready'", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Document not found")
    if user["role"] not in ("admin", "head_office") and row["package"] not in ("all", *user["packages"]):
        raise HTTPException(404, "Document not found")
    return row


def permitted_chunk(db, user, chunk_id: int):
    chunk = db.execute("SELECT * FROM chunks WHERE id=?", (chunk_id,)).fetchone()
    if not chunk:
        raise HTTPException(404, "Passage not found")
    doc = permitted_document(db, user, chunk["document_id"])
    return chunk, doc


@app.get("/", response_class=HTMLResponse)
def home():
    return (HERE / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/viewer", response_class=HTMLResponse)
def viewer():
    return (HERE / "static" / "viewer.html").read_text(encoding="utf-8")


class Login(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(body: Login):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE username=?", (body.username,)).fetchone()
        if not row or not password_ok(body.password, row["password_hash"]):
            raise HTTPException(401, "Invalid username or password")
        token = secrets.token_urlsafe(40)
        expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), row["id"], expires))
    response = JSONResponse({"ok": True})
    response.set_cookie("session", token, httponly=True, secure=os.getenv("COOKIE_SECURE") == "1",
                        samesite="strict", max_age=7*24*3600)
    return response


@app.post("/api/logout")
def logout(session: str | None = Cookie(None)):
    if session:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(session.encode()).hexdigest(),))
    response = JSONResponse({"ok": True})
    response.delete_cookie("session")
    return response


@app.get("/api/me")
def me(session: str | None = Cookie(None)):
    return current_user(session)


@app.get("/api/documents")
def documents(session: str | None = Cookie(None)):
    user = current_user(session)
    with connect() as db:
        if user["role"] == "admin":
            rows = db.execute("SELECT * FROM documents ORDER BY id DESC").fetchall()
        else:
            rows = db.execute("""SELECT * FROM documents WHERE active=1 AND status='ready'
                                 AND (package='all' OR package IN (SELECT package FROM user_packages WHERE user_id=?))
                                 ORDER BY issue_date DESC,id DESC""", (user["id"],)).fetchall()
        return [dict(row) for row in rows]


@app.post("/api/documents")
async def upload_document(session: str | None = Cookie(None), file: UploadFile = File(...),
                          title: str = Form(...), doc_type: str = Form(...), issue_date: str = Form(...),
                          effective_date: str = Form(...), package: str = Form("all"),
                          amends_document_id: int | None = Form(None), amends_clause: str | None = Form(None),
                          replaces_id: int | None = Form(None)):
    user = current_user(session)
    require_admin(user)
    if doc_type not in ("contract", "specification", "manual", "circular", "minutes", "memo", "other"):
        raise HTTPException(422, "Invalid document type")
    try:
        issue = date.fromisoformat(issue_date)
        effective = date.fromisoformat(effective_date)
    except ValueError:
        raise HTTPException(422, "Dates must use YYYY-MM-DD")
    if not title.strip() or len(title) > 160 or not re.fullmatch(r"all|[A-Za-z0-9_-]{1,30}", package):
        raise HTTPException(422, "Invalid title or package")
    if doc_type == "circular" and (not amends_document_id or not amends_clause):
        raise HTTPException(422, "Circular needs the amended document and clause")
    payload = await file.read(60*1024*1024 + 1)
    if len(payload) > 60*1024*1024 or not payload.startswith(b"%PDF"):
        raise HTTPException(422, "Upload a PDF no larger than 60 MB")
    try:
        pdf = fitz.open(stream=payload, filetype="pdf")
        if not pdf.page_count:
            raise ValueError("Empty PDF")
        pdf.close()
    except Exception:
        raise HTTPException(422, "Unreadable PDF")
    with connect() as db:
        if amends_document_id and not db.execute("SELECT 1 FROM documents WHERE id=?", (amends_document_id,)).fetchone():
            raise HTTPException(422, "Amended document does not exist")
        if replaces_id:
            old = db.execute("SELECT * FROM documents WHERE id=? AND active=1", (replaces_id,)).fetchone()
            if not old:
                raise HTTPException(422, "Document to replace is not active")
        filename = secrets.token_hex(20) + ".pdf"
        pdf_dir = DATA_DIR / "pdfs"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        (pdf_dir / filename).write_bytes(payload)
        try:
            db.execute("BEGIN IMMEDIATE")
            if replaces_id:
                db.execute("UPDATE documents SET active=0 WHERE id=?", (replaces_id,))
                db.execute("DELETE FROM chunks WHERE document_id=?", (replaces_id,))
                db.execute("UPDATE documents SET active=0 WHERE amends_document_id=? AND doc_type='circular'",
                           (replaces_id,))
            cur = db.execute("""INSERT INTO documents(title,filename,doc_type,issue_date,effective_date,package,
                                amends_document_id,amends_clause,replaces_id,status,active)
                                VALUES(?,?,?,?,?,?,?,?,?,'queued',0)""",
                             (title.strip(), filename, doc_type, str(issue), str(effective), package,
                              amends_document_id, amends_clause, replaces_id))
            new_id = cur.lastrowid
        except Exception:
            (pdf_dir / filename).unlink(missing_ok=True)
            raise
    return {"id": new_id, "status": "queued"}


class Ask(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    as_on: date | None = None
    conversation_id: int | None = None


def event(name: str, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/chat")
def chat(body: Ask, session: str | None = Cookie(None)):
    user = current_user(session)
    as_on = str(body.as_on or date.today())
    with connect() as db:
        previous = ""
        if body.conversation_id:
            conv = db.execute("SELECT * FROM conversations WHERE id=? AND user_id=?",
                              (body.conversation_id, user["id"])).fetchone()
            if not conv:
                raise HTTPException(404, "Conversation not found")
            row = db.execute("""SELECT text FROM messages WHERE conversation_id=? AND role='user'
                                ORDER BY id DESC LIMIT 1""", (body.conversation_id,)).fetchone()
            previous = row["text"] if row else ""
            conv_id = body.conversation_id
        else:
            conv_id = db.execute("INSERT INTO conversations(user_id,title) VALUES(?,?)",
                                 (user["id"], body.question[:80])).lastrowid
        db.execute("INSERT INTO messages(conversation_id,role,text) VALUES(?,'user',?)",
                   (conv_id, body.question))
        result = answer(db, user, body.question, as_on, previous)
        msg_id = db.execute("""INSERT INTO messages(conversation_id,role,text,citations_json)
                               VALUES(?,'assistant',?,?)""",
                            (conv_id, result["text"], json.dumps(result["citations"]))).lastrowid

    def stream():
        yield event("start", {"conversation_id": conv_id, "message_id": msg_id})
        words = re.findall(r"\S+\s*", result["text"])
        for i in range(0, len(words), 5):
            yield event("delta", {"text": "".join(words[i:i+5])})
        yield event("done", {"citations": result["citations"], "closest": result["closest"],
                             "used_model": result["used_model"]})
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@app.get("/api/conversations")
def conversations(session: str | None = Cookie(None)):
    user = current_user(session)
    with connect() as db:
        return [dict(row) for row in db.execute("SELECT * FROM conversations WHERE user_id=? ORDER BY id DESC",
                                                (user["id"],))]


@app.get("/api/conversations/{conversation_id}")
def conversation(conversation_id: int, session: str | None = Cookie(None)):
    user = current_user(session)
    with connect() as db:
        conv = db.execute("SELECT * FROM conversations WHERE id=? AND user_id=?",
                          (conversation_id, user["id"])).fetchone()
        if not conv:
            raise HTTPException(404, "Conversation not found")
        messages = []
        for row in db.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (conversation_id,)):
            item = dict(row)
            cites = json.loads(item.pop("citations_json"))
            if item["role"] == "assistant" and any(not db.execute("SELECT 1 FROM documents WHERE id=? AND active=1 AND status='ready'",
                                                                 (c["document_id"],)).fetchone() for c in cites):
                item["text"] = "This answer was invalidated because a source document was replaced. Ask again for the current version."
                cites = []
            item["citations"] = cites
            messages.append(item)
        return {"conversation": dict(conv), "messages": messages}


@app.get("/api/chunks/{chunk_id}")
def chunk_info(chunk_id: int, session: str | None = Cookie(None)):
    user = current_user(session)
    with connect() as db:
        chunk, doc = permitted_chunk(db, user, chunk_id)
        return {"id": chunk_id, "text": chunk["text"], "page": chunk["page"],
                "title": doc["title"], "document_id": doc["id"], "kind": chunk["kind"]}


@app.get("/api/chunks/{chunk_id}/page.png")
def page_png(chunk_id: int, session: str | None = Cookie(None)):
    user = current_user(session)
    with connect() as db:
        chunk, doc = permitted_chunk(db, user, chunk_id)
        pdf = fitz.open(DATA_DIR / "pdfs" / doc["filename"])
        page = pdf[chunk["page"]-1]
        for rect in json.loads(chunk["rects_json"]):
            shape = page.new_shape()
            shape.draw_rect(fitz.Rect(rect))
            shape.finish(fill=(1, .87, .25), color=(.95, .55, 0), fill_opacity=.28, stroke_opacity=.65)
            shape.commit()
        png = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes("png")
        pdf.close()
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/documents/{document_id}/file")
def document_file(document_id: int, session: str | None = Cookie(None)):
    user = current_user(session)
    with connect() as db:
        doc = permitted_document(db, user, document_id)
        return FileResponse(DATA_DIR / "pdfs" / doc["filename"], media_type="application/pdf",
                            filename=doc["title"] + ".pdf", content_disposition_type="inline")


class Feedback(BaseModel):
    message_id: int
    rating: int
    comment: str = Field(default="", max_length=1000)


@app.post("/api/feedback")
def feedback(body: Feedback, session: str | None = Cookie(None)):
    user = current_user(session)
    if body.rating not in (-1, 1):
        raise HTTPException(422, "Rating must be -1 or 1")
    with connect() as db:
        row = db.execute("""SELECT m.id FROM messages m JOIN conversations c ON c.id=m.conversation_id
                            WHERE m.id=? AND m.role='assistant' AND c.user_id=?""",
                         (body.message_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Answer not found")
        db.execute("""INSERT INTO feedback(message_id,user_id,rating,comment) VALUES(?,?,?,?)
                      ON CONFLICT(message_id) DO UPDATE SET rating=excluded.rating,comment=excluded.comment""",
                   (body.message_id, user["id"], body.rating, body.comment))
    return {"ok": True}


@app.get("/api/feedback")
def feedback_list(session: str | None = Cookie(None)):
    user = current_user(session)
    require_admin(user)
    with connect() as db:
        return [dict(r) for r in db.execute("""SELECT f.*,u.username,m.text AS answer_text
                           FROM feedback f JOIN users u ON u.id=f.user_id JOIN messages m ON m.id=f.message_id
                           ORDER BY f.id DESC""")]
