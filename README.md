
## mdico — 

Hey — I built this project while I was learning how retrieval-augmented generation (RAG) works for domain documents (pharma SOPs, safety reports, etc.). The goal was simple: ask plain-English questions about a folder of documents and get answers that point back to the exact source paragraphs so you can verify them.


## TL;DR

- What it does: ingest files (PDF/TXT/DOCX), clean and chunk text, compute embeddings, store vectors in a local ChromaDB, and serve a small API that answers questions using retrieved context + a text generator.
- Why I built it: I was tired of digging through big PDFs to find a single procedure or side effect — I wanted quick answers with traceable sources.
- Where to start: see the Quick start below. The backend lives in `backend/` and the frontend in `frontend/`.

## What you'll find in this repo

- `backend/` — ingestion scripts, embedding/index steps, and a tiny FastAPI app (`backend/app.py`).
- `frontend/` — a minimal React + Vite UI that calls the backend and shows retrieved passages and model answers.
- `data/raw/` and `data/processed/` — put raw docs in `data/raw/`; processed chunks land in `data/processed/`.
- `backend/chroma_db/` — a Chroma snapshot; useful to avoid re-indexing while iterating.

## How I built it (short, student version)

1. I started by writing a tiny parser that extracts text from PDFs and plain text files and does some basic cleanup (remove headers/footers where obvious, fix newlines).
2. I split documents into semantic-ish chunks (kept sentences/paragraph boundaries where possible) with a small overlap so retrieval has context.
3. I made embeddings pluggable — you can use a local sentence-transformer or a cloud provider. For this repo I wired a simple local embedding flow and a Chroma DB collection.
4. For answering: retrieve top-k chunks for a question, build a short prompt containing those chunks, and send it to a generator (cloud or local). The answer is returned with the retrieved sources for verification.

This was an exercise in prototyping and reproducibility — I wrote small tests and kept the pieces loosely coupled so you can swap components.

## Quick start (editor-friendly, Windows PowerShell + Windows paths shown)

Prereqs

- Python 3.10+ (3.11 tested)
- Node.js + npm (for the frontend)

1) Clone the repo

```powershell
git clone <REPO_URL>
cd Ai_wrapper_basics
```

2) Backend: create a venv and install

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

3) Configure secrets

- This repo has a `backend/.env` (edit it) — there isn't a `.env.example` in the tree, so either edit that file or create `backend/.env` with your keys (for example, `OPENAI_API_KEY=` or `GOOGLE_API_KEY=` depending on which provider you use).

4) Add documents

Put PDFs, DOCX, or TXT files into the top-level `data/raw/` folder. Example files are in `data/raw/` in this repo.

5) Ingest and build the index

```powershell
# from the repo root (or cd into backend)
python backend/scripts/ingest.py --source data/raw --out data/processed --recursive
python backend/scripts/embed_index.py --input data/processed --index_dir backend/chroma_db --rebuild
```

6) Run the API

```powershell
# from the repo root
uvicorn backend.app:app --reload --port 8000
```

7) Run the frontend

```powershell
cd frontend
npm install
npm run dev
```

Open the frontend (Vite default shows the URL in the terminal, commonly http://localhost:5173) and try a question like "What are the common side effects mentioned for DrugX?".

## API (short)

- POST /query — body: `{ "question": "...", "top_k": 3 }` — returns the generated answer plus the retrieved passages and source metadata.
- POST /ingest — convenience endpoint to run ingestion (useful for demos; the scripts are the canonical way).
- GET /status — returns index/collection status.

Exact behavior and parameters live in `backend/app.py` and the scripts in `backend/scripts/`.

## Tests

- There are a couple of tests in `backend/tests/` and `backend/test_embed.py`. Run them from the `backend/` folder with `pytest` (install `pytest` into the backend venv first if needed).

## Tips I learned (so you don't relearn them)

- Keep chunks semantic — don't split mid-sentence or mid-table unless you have to.
- Cache embeddings during development; they cost time and money if you use cloud APIs.
- Always return provenance (file name, page, chunk id) with answers so you can verify facts.

## Limitations

This is a student project and not production-ready. Expect the usual caveats: models can hallucinate, parsers can miss OCR text, and indexes grow quickly without pruning or sharding.

## Next steps you might want me to implement

- Add a tiny `backend/.env.example` with placeholders for common keys.
- Add a HEALTH endpoint that does a quick generator credential check.
- Add a local fallback generator so the demo works without any cloud keys.

If you'd like, tell me which of those to add and I can open a PR with the change.

---

Happy hacking — and remember to double-check sources before trusting clinical/regulatory content.

— a student who learned a lot from building this



