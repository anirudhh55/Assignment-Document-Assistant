import json
import time

import fitz
import pytest
from fastapi.testclient import TestClient

from app import db, indexer, seed
from app.retrieval import answer, retrieve


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "assistant.db")
    monkeypatch.setattr(indexer, "DATA_DIR", tmp_path)
    monkeypatch.setattr(seed, "DATA_DIR", tmp_path)
    from app import main
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    db.init_db()
    seed.seed_sample()
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM documents")]
    for doc_id in ids:
        indexer.process_document(doc_id)
    with db.connect() as conn:
        assert all(r[0] == "ready" for r in conn.execute("SELECT status FROM documents"))
    return main.app


def user(conn, name):
    return dict(conn.execute("SELECT id,role FROM users WHERE username=?", (name,)).fetchone())


def test_clause_chunking_and_table_row(isolated):
    with db.connect() as conn:
        clauses = conn.execute("SELECT clause,text FROM chunks WHERE document_id=2 AND kind='clause'").fetchall()
        assert {r["clause"] for r in clauses} == {"401.2", "401.5", "505.3", "505.6", "507.4", "509.2"}
        assert "505.6" not in next(r["text"] for r in clauses if r["clause"] == "505.3")
        tables = conn.execute("SELECT text FROM chunks WHERE document_id=3 AND kind='table'").fetchall()
        assert len(tables) == 2
        assert "DBM | core density | one per 1000 m2 | 92 percent Gmm" in tables[0]["text"]
        response = answer(conn, user(conn, "head"), "What is the DBM core density test frequency?", "2026-01-01")
        assert "DBM | core density | one per 1000 m2" in response["text"]


def test_retrieval_access_filter_and_file_access(isolated):
    with db.connect() as conn:
        engineer = user(conn, "engineer1")
        passages = retrieve(conn, engineer, "Who supplies the PKG-2 bridge bearings?", "2026-01-01")
        assert not any(p["doc_id"] == 7 for p in passages)
        no_answer = answer(conn, engineer, "Who supplies the PKG-2 bridge bearings?", "2026-01-01")
        assert not no_answer["citations"]
        pkg2_chunk = conn.execute("SELECT id FROM chunks WHERE document_id=7 LIMIT 1").fetchone()[0]
    with TestClient(isolated) as client:
        client.post("/api/login", json={"username": "engineer1", "password": "engineer123"})
        assert client.get("/api/documents/7/file").status_code == 404
        assert client.get(f"/api/chunks/{pkg2_chunk}").status_code == 404
        assert client.get(f"/api/chunks/{pkg2_chunk}/page.png").status_code == 404


def test_latest_amendment_and_as_on_date(isolated):
    with db.connect() as conn:
        head = user(conn, "head")
        old = answer(conn, head, "What does clause 505.3 say?", "2025-04-30")
        assert "98 percent" in old["text"]
        assert {c["document_id"] for c in old["citations"]} == {2}
        new = answer(conn, head, "What does clause 505.3 say?", "2025-05-01")
        assert "99 percent" in new["text"]
        assert {c["document_id"] for c in new["citations"]} == {2, 4}
        assert "changes clause 505.3" in new["text"]


def test_scanned_page_and_no_guessing(isolated):
    with db.connect() as conn:
        row = conn.execute("SELECT kind,text FROM chunks WHERE document_id=8").fetchone()
        assert row["kind"] == "ocr"
        assert "Night paving requires two illuminated" in row["text"]
        head = user(conn, "head")
        found = answer(conn, head, "How many illuminated flagmen are needed for night paving?", "2026-01-01")
        assert any(c["document_id"] == 8 for c in found["citations"])
        missing = answer(conn, head, "What is the helicopter landing fee?", "2026-01-01")
        assert "could not find" in missing["text"]
        assert not missing["citations"]


def test_follow_up_uses_previous_topic(isolated):
    with db.connect() as conn:
        result = answer(conn, user(conn, "head"), "and for DBM?", "2026-01-01",
                        "What is the WMM density test frequency?")
        assert "DBM | core density | one per 1000 m2" in result["text"]


def test_equal_rank_conflict_shows_both_dates(isolated):
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((50, 90), "Clause 13.3. The interim certificate is due within 18 days.")
    pdf.save(db.DATA_DIR / "pdfs" / "alternate-contract.pdf")
    pdf.close()
    with db.connect() as conn:
        doc_id = conn.execute("""INSERT INTO documents(title,filename,doc_type,issue_date,effective_date,package)
                                 VALUES('Alternate Conditions','alternate-contract.pdf','contract','2025-03-01','2025-03-01','all')""").lastrowid
    indexer.process_document(doc_id)
    with db.connect() as conn:
        result = answer(conn, user(conn, "head"), "What does clause 13.3 say?", "2026-01-01")
        assert "Two documents of equal rank" in result["text"]
        assert {c["document_id"] for c in result["citations"]} == {1, doc_id}


def test_replacement_removes_old_passages_and_rebinds_circular(isolated):
    new_pdf = fitz.open()
    page = new_pdf.new_page()
    page.insert_text((50, 90), "Clause 505.3. WMM baseline compaction must reach 97 percent of maximum dry density.")
    page.insert_text((50, 130), "Clause 401.5. GSB compacted thickness was revised in this corrected version.")
    payload = new_pdf.tobytes()
    new_pdf.close()
    with TestClient(isolated) as client:
        client.post("/api/login", json={"username": "admin", "password": "admin123"})
        uploaded = client.post("/api/documents", files={"file": ("corrected.pdf", payload, "application/pdf")},
                               data={"title": "Technical Specification", "doc_type": "specification",
                                     "issue_date": "2025-01-02", "effective_date": "2025-01-02",
                                     "package": "all", "replaces_id": "2"})
        assert uploaded.status_code == 200
        new_id = uploaded.json()["id"]
        with db.connect() as conn:
            assert conn.execute("SELECT active FROM documents WHERE id=2").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM chunks WHERE document_id=2").fetchone()[0] == 0
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            with db.connect() as conn:
                status = conn.execute("SELECT status FROM documents WHERE id=?", (new_id,)).fetchone()[0]
            if status == "ready":
                break
            time.sleep(.1)
        assert status == "ready"
        assert client.get("/api/documents/2/file").status_code == 404
    with db.connect() as conn:
        head = user(conn, "head")
        passages = retrieve(conn, head, "WMM baseline compaction", "2026-01-01")
        assert all(p["doc_id"] != 2 for p in passages)
        assert conn.execute("SELECT amends_document_id FROM documents WHERE id=4").fetchone()[0] == new_id
        result = answer(conn, head, "What does clause 505.3 say?", "2026-01-01")
        assert {c["document_id"] for c in result["citations"]} == {new_id, 4}


def test_feedback_is_owned_and_admin_only(isolated):
    with TestClient(isolated) as client:
        client.post("/api/login", json={"username": "engineer1", "password": "engineer123"})
        response = client.post("/api/chat", json={"question": "What does clause 13.3 say?"})
        assert response.status_code == 200
        start = next(line for line in response.text.splitlines() if line.startswith("data:"))
        message_id = json.loads(start[5:])["message_id"]
        assert client.post("/api/feedback", json={"message_id": message_id, "rating": 1}).status_code == 200
        assert client.get("/api/feedback").status_code == 403
        client.post("/api/logout")
        client.post("/api/login", json={"username": "engineer2", "password": "engineer123"})
        assert client.post("/api/feedback", json={"message_id": message_id, "rating": -1}).status_code == 404
