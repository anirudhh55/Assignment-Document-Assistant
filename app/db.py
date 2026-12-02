import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "data")).resolve()
DB_PATH = DATA_DIR / "assistant.db"


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return f"{salt}${digest.hex()}"


def password_ok(password: str, stored: str) -> bool:
    salt = stored.split("$", 1)[0]
    return secrets.compare_digest(password_hash(password, salt), stored)


@contextmanager
def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
          display_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','engineer','head_office'))
        );
        CREATE TABLE IF NOT EXISTS user_packages (
          user_id INTEGER NOT NULL REFERENCES users(id), package TEXT NOT NULL,
          PRIMARY KEY(user_id, package)
        );
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS documents (
          id INTEGER PRIMARY KEY, title TEXT NOT NULL, filename TEXT NOT NULL,
          doc_type TEXT NOT NULL, issue_date TEXT NOT NULL, effective_date TEXT NOT NULL,
          package TEXT NOT NULL, amends_document_id INTEGER REFERENCES documents(id),
          amends_clause TEXT, replaces_id INTEGER REFERENCES documents(id),
          status TEXT NOT NULL DEFAULT 'queued', error TEXT, active INTEGER NOT NULL DEFAULT 0,
          page_count INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS chunks (
          id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id),
          page INTEGER NOT NULL, ordinal INTEGER NOT NULL, kind TEXT NOT NULL,
          clause TEXT, text TEXT NOT NULL, rects_json TEXT NOT NULL,
          UNIQUE(document_id,page,ordinal)
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(text, content='chunks', content_rowid='id');
        CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
          INSERT INTO chunk_fts(rowid,text) VALUES(new.id,new.text);
        END;
        CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
          INSERT INTO chunk_fts(chunk_fts,rowid,text) VALUES('delete',old.id,old.text);
        END;
        CREATE TABLE IF NOT EXISTS conversations (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
          title TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
          role TEXT NOT NULL CHECK(role IN ('user','assistant')),
          text TEXT NOT NULL, citations_json TEXT NOT NULL DEFAULT '[]',
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS feedback (
          id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL UNIQUE REFERENCES messages(id),
          user_id INTEGER NOT NULL REFERENCES users(id), rating INTEGER NOT NULL CHECK(rating IN (-1,1)),
          comment TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_docs_active ON documents(active,status,effective_date,package);
        CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(document_id,page);
        """)
        demo = [
            ("admin", "Admin", "admin", "admin123", []),
            ("engineer1", "Engineer PKG-1", "engineer", "engineer123", ["PKG-1"]),
            ("engineer2", "Engineer PKG-2", "engineer", "engineer123", ["PKG-2"]),
            ("head", "Head Office", "head_office", "head123", []),
        ]
        for username, name, role, password, packages in demo:
            db.execute("INSERT OR IGNORE INTO users(username,password_hash,display_name,role) VALUES(?,?,?,?)",
                       (username, password_hash(password), name, role))
            user_id = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()[0]
            for package in packages:
                db.execute("INSERT OR IGNORE INTO user_packages VALUES(?,?)", (user_id, package))
