import json
import os
import re

import httpx

from .indexer import CLAUSE_RE

STOP = set("a an and are as at be by can clause date do does for from how in is it of on or the to what when which with say tell me about please requirement requirements rule frequency".split())
TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*", re.I)


def terms(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP and len(t) > 1]


def access_sql(user: dict, as_on: str) -> tuple[str, list]:
    clause = "d.active=1 AND d.status='ready' AND d.effective_date<=?"
    params = [as_on]
    if user["role"] not in ("admin", "head_office"):
        clause += " AND (d.package='all' OR EXISTS (SELECT 1 FROM user_packages up WHERE up.user_id=? AND up.package=d.package))"
        params.append(user["id"])
    return clause, params


def _score(question: str, row: dict) -> float:
    q = set(terms(question))
    t = set(terms(row["text"]))
    if not q:
        return 0
    overlap_terms = q & t
    overlap = len(overlap_terms)
    weight = lambda word: 2.5 if len(word) >= 10 else 1.0
    score = sum(weight(w) for w in overlap_terms) / sum(weight(w) for w in q) + min(overlap, 5) * .06
    if row["kind"] == "table" and any(w in question.lower() for w in ("table", "frequency", "row", "test")):
        score += .2
    clause = CLAUSE_RE.search(question)
    if clause and (row["clause"] == clause.group(1) or clause.group(1) in row["text"]):
        score += 3
    return score


def retrieve(db, user: dict, question: str, as_on: str, limit: int = 5) -> list[dict]:
    filter_sql, filter_params = access_sql(user, as_on)
    query_terms = list(dict.fromkeys(terms(question)))[:12]
    if not query_terms:
        return []
    fts_query = " OR ".join('"' + t.replace('"', '') + '"' for t in query_terms)
    rows = db.execute(f"""
        SELECT c.*, d.title, d.doc_type, d.issue_date, d.effective_date, d.package,
               d.amends_document_id, d.amends_clause, d.id AS doc_id
        FROM chunk_fts f JOIN chunks c ON c.id=f.rowid JOIN documents d ON d.id=c.document_id
        WHERE chunk_fts MATCH ? AND {filter_sql} LIMIT 250
        """, [fts_query, *filter_params]).fetchall()
    found = {row["id"]: dict(row) for row in rows}
    match = CLAUSE_RE.search(question)
    if match:
        more = db.execute(f"""
            SELECT c.*, d.title, d.doc_type, d.issue_date, d.effective_date, d.package,
                   d.amends_document_id, d.amends_clause, d.id AS doc_id
            FROM chunks c JOIN documents d ON d.id=c.document_id
            WHERE (c.clause=? OR c.text LIKE ?) AND {filter_sql} LIMIT 100
            """, [match.group(1), f"%{match.group(1)}%", *filter_params]).fetchall()
        found.update({row["id"]: dict(row) for row in more})
    ranked = sorted(found.values(), key=lambda r: (_score(question, r), r["effective_date"]), reverse=True)
    return [dict(r, score=_score(question, r)) for r in ranked[:limit]]


def _citation(row: dict) -> dict:
    return {"chunk_id": row["id"], "document_id": row["doc_id"],
            "title": row["title"], "page": row["page"], "kind": row["kind"],
            "snippet": row["text"][:360]}


def _label(row: dict) -> str:
    return f"[{row['title']}, page {row['page']}]"


def _best_extract(question: str, row: dict) -> str:
    text = row["text"].strip()
    if row["kind"] == "table":
        lines = [x.strip() for x in text.splitlines() if x.strip()]
        if not lines:
            return text
        query = set(terms(question))
        choices = sorted(lines[1:], key=lambda line: len(query & set(terms(line))), reverse=True)
        return "Table row: " + (lines[0] + " / " + choices[0] if choices else lines[0])
    text = re.sub(r"(?<![.!?])\n", " ", text)
    lines = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n", text) if x.strip()]
    if not lines:
        return text
    query = set(terms(question))
    best = max(lines, key=lambda line: len(query & set(terms(line))))
    # Preserve complete clauses when they are short enough for an exact-clause question.
    if CLAUSE_RE.search(question) and len(text) <= 850:
        return text.replace("\n", " ")
    return best[:650]


def _amendment(db, user: dict, base: dict, as_on: str):
    if not base.get("clause") or base["doc_type"] == "circular":
        return None
    filter_sql, params = access_sql(user, as_on)
    row = db.execute(f"""
        SELECT c.*, d.title, d.doc_type, d.issue_date, d.effective_date, d.package,
               d.amends_document_id, d.amends_clause, d.id AS doc_id
        FROM documents d JOIN chunks c ON c.document_id=d.id
        WHERE d.doc_type='circular' AND d.amends_document_id=? AND d.amends_clause=?
          AND {filter_sql}
        ORDER BY d.effective_date DESC,d.id DESC,CASE WHEN c.kind='clause' THEN 0 ELSE 1 END,c.page,c.ordinal LIMIT 1
        """, [base["doc_id"], base["clause"], *params]).fetchone()
    return dict(row) if row else None


def _base_for_circular(db, user: dict, circular: dict, as_on: str):
    if not circular.get("amends_document_id"):
        return None
    filter_sql, params = access_sql(user, as_on)
    row = db.execute(f"""
        SELECT c.*, d.title, d.doc_type, d.issue_date, d.effective_date, d.package,
               d.amends_document_id, d.amends_clause, d.id AS doc_id
        FROM chunks c JOIN documents d ON d.id=c.document_id
        WHERE d.id=? AND (c.clause=? OR c.text LIKE ?) AND {filter_sql}
        ORDER BY c.page,c.ordinal LIMIT 1
        """, [circular["amends_document_id"], circular["amends_clause"],
                 f"%{circular['amends_clause']}%", *params]).fetchone()
    return dict(row) if row else None


def _circular_rule_chunk(db, circular: dict):
    row = db.execute("""SELECT c.*, d.title,d.doc_type,d.issue_date,d.effective_date,d.package,
                        d.amends_document_id,d.amends_clause,d.id AS doc_id
                        FROM chunks c JOIN documents d ON d.id=c.document_id
                        WHERE d.id=? ORDER BY CASE WHEN c.kind='clause' THEN 0 ELSE 1 END,c.page,c.ordinal LIMIT 1""",
                     (circular["doc_id"],)).fetchone()
    return dict(row) if row else circular


def _llm_pick(question: str, candidates: list[str]) -> int | None:
    """The model selects a source sentence; server constructs the final cited text."""
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        return None
    prompt = "Select the one numbered source extract that directly answers the question. Return only its number, or 0 if none.\nQuestion: " + question + "\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(candidates))
    try:
        response = httpx.post("https://api.openai.com/v1/responses",
                              headers={"Authorization": f"Bearer {key}"},
                              json={"model": os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
                                    "instructions": "Choose only an evidence extract. Do not answer the question.",
                                    "input": prompt, "max_output_tokens": 10}, timeout=25)
        response.raise_for_status()
        data = response.json()
        text = " ".join(part.get("text", "") for item in data.get("output", [])
                        for part in item.get("content", []) if part.get("type") == "output_text")
        match = re.fullmatch(r"\s*(\d+)\s*", text)
        if match and 1 <= int(match.group(1)) <= len(candidates):
            return int(match.group(1)) - 1
    except Exception:
        pass
    return None


def answer(db, user: dict, question: str, as_on: str, previous_question: str = "") -> dict:
    # Resolve short follow-ups using the prior user turn, without exposing previous answers as evidence.
    expanded = question
    if previous_question and (question.lower().startswith(("and ", "what about", "for ")) or len(terms(question)) < 3):
        layer = re.search(r"\b(Embankment|Subgrade|GSB|WMM|DBM|BC)\b", question, re.I)
        previous_layer = re.search(r"\b(Embankment|Subgrade|GSB|WMM|DBM|BC)\b", previous_question, re.I)
        if layer and previous_layer and layer.group(1).lower() != previous_layer.group(1).lower():
            expanded = re.sub(r"\b" + re.escape(previous_layer.group(1)) + r"\b",
                              layer.group(1), previous_question, flags=re.I)
        else:
            expanded = previous_question + " " + question
    passages = retrieve(db, user, expanded, as_on, limit=5)
    match = CLAUSE_RE.search(expanded)
    overlap = len(set(terms(expanded)) & set(terms(passages[0]["text"]))) if passages else 0
    if not passages or passages[0]["score"] < .38 or (overlap < 2 and not match):
        return {"text": "I could not find an answer in the documents available to you.",
                "citations": [], "closest": [_citation(p) for p in passages[:3]], "used_model": False}
    top = passages[0]
    base = _base_for_circular(db, user, top, as_on) if top["doc_type"] == "circular" else top
    amended = _circular_rule_chunk(db, top) if top["doc_type"] == "circular" else _amendment(db, user, top, as_on)
    if amended and base:
        original = _best_extract(expanded, base)
        changed = _best_extract(expanded, amended)
        text = (f"Original clause: {original} {_label(base)}\n"
                f"Amended rule effective {amended['effective_date']}: {changed} {_label(amended)}\n"
                f"The circular changes clause {amended['amends_clause']} from the original wording to the amended wording above. {_label(base)} {_label(amended)}")
        return {"text": text, "citations": [_citation(base), _citation(amended)],
                "closest": [], "used_model": False}
    if top.get("clause") and top["doc_type"] != "circular":
        filter_sql, params = access_sql(user, as_on)
        other_row = db.execute(f"""
            SELECT c.*,d.title,d.doc_type,d.issue_date,d.effective_date,d.package,
                   d.amends_document_id,d.amends_clause,d.id AS doc_id
            FROM chunks c JOIN documents d ON d.id=c.document_id
            WHERE c.clause=? AND d.doc_type=? AND d.id<>? AND d.amends_document_id IS NULL
              AND {filter_sql}
            ORDER BY d.issue_date DESC,d.id DESC LIMIT 1
            """, [top["clause"], top["doc_type"], top["doc_id"], *params]).fetchone()
        if other_row and re.sub(r"\s+", " ", other_row["text"]).strip() != re.sub(r"\s+", " ", top["text"]).strip():
            other = dict(other_row)
            text = (f"Two documents of equal rank give different wording for clause {top['clause']}.\n"
                    f"{top['issue_date']}: {_best_extract(expanded, top)} {_label(top)}\n"
                    f"{other['issue_date']}: {_best_extract(expanded, other)} {_label(other)}")
            return {"text": text, "citations": [_citation(top), _citation(other)],
                    "closest": [], "used_model": False}
    candidates = [_best_extract(expanded, p) for p in passages]
    picked = _llm_pick(expanded, candidates)
    selected = passages[picked] if picked is not None else top
    excerpt = candidates[picked] if picked is not None else candidates[0]
    return {"text": f"{excerpt} {_label(selected)}", "citations": [_citation(selected)],
            "closest": [], "used_model": picked is not None}
