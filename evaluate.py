import json
from datetime import date
from pathlib import Path

from app.db import connect, init_db
from app.indexer import process_document
from app.retrieval import answer, retrieve
from app.seed import seed_sample


def main():
    init_db()
    seed_sample()
    with connect() as db:
        ids = [r[0] for r in db.execute("SELECT id FROM documents WHERE status!='ready'")]
    for doc_id in ids:
        process_document(doc_id)
    questions = json.loads(Path("eval_questions.json").read_text(encoding="utf-8"))
    hits = cites = 0
    results = []
    with connect() as db:
        user = dict(db.execute("SELECT id,role FROM users WHERE username='head'").fetchone())
        for item in questions:
            passages = retrieve(db, user, item["question"], str(date.today()), 5)
            hit = any(p["title"] == item["document"] and p["page"] == item["page"] for p in passages)
            response = answer(db, user, item["question"], str(date.today()))
            cited = any(c["title"] == item["document"] and c["page"] == item["page"] for c in response["citations"])
            hits += hit
            cites += cited
            results.append({**item, "top5_hit": hit, "answer_cites": cited,
                            "retrieved": [f"{p['title']} p{p['page']}" for p in passages]})
    metrics = {"questions": len(questions), "top5_hits": hits,
               "top5_rate": round(hits/len(questions), 4), "answer_cites": cites,
               "citation_rate": round(cites/len(questions), 4), "results": results}
    Path("evaluation_results.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"Top-5 page recall: {hits}/{len(questions)} ({metrics['top5_rate']:.1%})")
    print(f"Answer citation accuracy: {cites}/{len(questions)} ({metrics['citation_rate']:.1%})")
    for item in results:
        if not item["top5_hit"] or not item["answer_cites"]:
            print("MISS", item["question"], "=>", item["retrieved"])


if __name__ == "__main__":
    main()
