# Project Document Assistant — Assignment 3

A web app for project engineers to ask questions against uploaded PDFs. It cites the exact PDF and page, highlights the source passage, applies effective dated circulars, and filters restricted documents **inside the retrieval SQL** before answer generation.

The assignment mentions a Rodic Day 0 set of roughly 25 PDFs. Those files were not supplied with this request. The app starts with eight **fictional** PDFs: contract, specification, quality manual with tables, two amending circulars, package restricted minutes, and a truly image only scanned memo. Upload the real PDFs as admin when available.

## One-command start

With Docker Desktop running:

```powershell
docker compose up --build
```

Open <http://localhost:8000>. The app generates sample PDFs, queues them, and indexes them in the background. The scanned memo needs Tesseract, already installed in the Docker image. Data persists in the `assistant_data` Docker volume. Stop with `Ctrl+C`.

### Local Python start

```powershell
python -m pip install -r requirements.txt
python run.py
```

Python 3.12 or newer is recommended. For OCR on Windows, install [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) and set `TESSERACT_CMD` if it is not at `C:\Program Files\Tesseract-OCR\tesseract.exe`. Without OCR, image only uploads show a failed indexing status with the reason; text PDFs still work.

## Demo sign-ins

| Account | Password | Access |
| --- | --- | --- |
| `admin` | `admin123` | Uploads, all documents, feedback |
| `engineer1` | `engineer123` | Global documents and PKG-1 minutes |
| `engineer2` | `engineer123` | Global documents and PKG-2 minutes |
| `head` | `head123` | All documents |

These are demo credentials. Change them before exposing a deployment beyond the assessment panel.

## Model and API key

The optional model is **`gpt-4.1-mini` via the OpenAI Responses API**. Copy `.env.example` to `.env`, set `OPENAI_API_KEY`, and optionally change `OPENAI_MODEL`. With Docker Compose, `.env` values are passed into the container. On Render, set them as environment variables. The key stays server side. [OpenAI Responses API reference](https://developers.openai.com/api/reference/resources/responses/methods/create).

The model selects which retrieved source extract answers a question. The server constructs the displayed answer from that extract and attaches citations from the actual retrieved passage. If the model call fails or no key is set, the same grounded extractive flow works without an external dependency. The UI streams the final answer over server sent events. It does not stream raw model tokens; this prevents unverified text from appearing before citation checks.

## What to demonstrate

1. Ask **“What does clause 505.3 say?”**. The answer cites Technical Specification page 2 and Circular 06 page 1, and explains the 98% to 99% change.
2. Set **As on** to `2025-04-30` and ask again. Only the original rule is in force. Set it to `2025-05-01` to see the amendment.
3. Ask **“What is the DBM core density test frequency?”** and open the Quality Manual citation to see the table row highlighted.
4. Ask **“What does the scanned safety memo require for night paving?”** to show OCR.
5. Sign in as `engineer1` and ask about PKG-2 bridge bearings. No restricted passage reaches retrieval or the model. Direct `/api/documents/7/file` and `/api/chunks/<PKG-2 chunk>` requests return 404.
6. Ask an unanswerable question. The app says it cannot find an answer and offers closest accessible passages.
7. As admin, upload a corrected PDF using **Replace active document ID**. The old version becomes unavailable immediately; its prior chat answers are invalidated in history.

See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for a 3–5 minute recording outline.

## Architecture and data model

```text
Browser → FastAPI routes → authentication / role checks
                       → access-filtered SQLite FTS5 retrieval → amendment resolver
                       → optional model extract selector → cited answer → SSE
Admin upload → PDF validation → durable documents queue → indexing thread
                                               ├─ PyMuPDF text + page rectangles
                                               ├─ table extraction as one chunk
                                               └─ Tesseract OCR for image-only pages
```

SQLite stores `users`, `user_packages`, hashed `sessions`, `documents`, `chunks`, FTS5 `chunk_fts`, `conversations`, `messages`, and `feedback`. PDF bytes live as files under `DATA_DIR/pdfs`. Each chunk records document ID, physical page number, clause number if found, kind (`text`, `clause`, `table`, `ocr`), text, and highlight rectangles. Replacement deletes the old chunks from FTS5 immediately. The old PDF remains physically stored for audit but is inactive and inaccessible.

The stack is FastAPI + SQLite FTS5 + PyMuPDF + Tesseract + plain JavaScript. It has one application process, no external database or search server, and starts with sample data. FTS5 handles exact clause and keyword searches; clause number lookup is boosted explicitly. This is suitable for the case study size and easy to run on the panel's laptop. At larger scale, move storage and queues to managed services.

### Security rules

- Passwords use PBKDF2 with per-user salt. Session tokens are random, stored as hashes, and sent in `HttpOnly` `SameSite=Strict` cookies. Set `COOKIE_SECURE=1` for HTTPS hosting.
- Search joins active, ready documents and applies package visibility in the SQL predicate **before** any passage is ranked or sent to the model.
- PDF files, rendered highlighted pages, chunk detail, conversations, feedback, and upload routes all check role or ownership on the server.
- Text is rendered with DOM text nodes in the browser to avoid HTML from documents executing as code.
- Uploads are validated as readable PDFs and limited to 60 MB.

## Rules and assumptions

- “Latest” means the circular with the most recent `effective_date` on or before the selected **As on** date. The base clause and circular are both cited. A circular only amends its explicitly named document and clause.
- Admin and head office can see every package; engineers see global documents plus packages assigned in `user_packages`.
- Exact clause requests are boosted in retrieval and the source clause is shown verbatim apart from PDF line-wrap whitespace. Table answers include the header and selected row.
- Two accessible documents of the same type containing the same clause number, with neither recorded as an amendment, are shown side by side with issue dates. The assistant does not choose one.
- A corrected upload makes its prior version and dependent circulars temporarily unavailable as soon as upload succeeds. Once indexing succeeds, the circular links to the corrected version. If indexing fails, an admin must upload a valid replacement; no old text is served.
- The demo PDF set is much smaller than the assignment's expected Day 0 set. Metrics below describe **only these 27 fictional sample questions**, not hidden panel questions or real project accuracy.
- A missing answer is determined by lexical evidence thresholds. The response includes the nearest authorized passages for review. Semantic paraphrases outside indexed vocabulary may be missed; this is a known limitation of the local keyword retrieval choice.
- The assignment did not identify a Rodic-assigned variant. This implementation covers A (exact clause), B (table row), C (as-on date), and D (equal-rank conflict) in one build.

## Tests and evaluation

```powershell
python -m pytest -q
python evaluate.py
```

`tests/test_rules.py` covers clause/table chunking, OCR, SQL access filtering and direct endpoint denial, amendment effective dates, replacement and circular rebinding, no-answer behavior, follow-up questions, and feedback ownership. `eval_questions.json` contains 27 questions with expected document and page. `evaluate.py` writes `evaluation_results.json` and reports:

| Measure on fictional sample set | Result |
| --- | ---: |
| Expected page in top 5 retrieved passages | 27 / 27 (100%) |
| Answer cites expected page | 27 / 27 (100%) |

## Deploy on Render

1. Push this folder as a GitHub repository. In Render choose **New → Web Service**, connect the repository, and use its Dockerfile. Keep the Docker command from the Dockerfile (`python run.py`).
2. Add a persistent disk mounted at `/app/data` and set `DATA_DIR=/app/data`. The app stores both SQLite and PDF files there. Render's default filesystem is ephemeral, and a persistent disk is available on paid web services. [Render persistent disks](https://render.com/docs/disks).
3. Set `COOKIE_SECURE=1`, `OPENAI_API_KEY=<panel key>`, and optionally `OPENAI_MODEL=gpt-4.1-mini` in Render environment settings. Use `/health` as the health-check path. The app listens on Render's `PORT` variable. [Render Docker deployment](https://render.com/docs/docker), [web services](https://render.com/docs/web-services).
4. Deploy and wait for indexing statuses to become `ready`. Sign in as admin and replace the fictional documents with the real project PDFs.

Render's persistent disk binds to one service instance, so this SQLite demo should run as **one instance**. For multi-instance production hosting, migrate to PostgreSQL, object storage, and a shared worker queue.

## Repository submission

This folder is ready to commit and push. A public Git link requires a GitHub account or remote repository; no account credentials are stored in this project. The case study also asks for a 3–5 minute screen recording and a 10–12 slide deck. The deck is in `outputs/` and the recording outline is in `DEMO_SCRIPT.md`.
