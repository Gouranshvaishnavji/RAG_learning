# PharmaDoc RAG Assistant — Project Documentation

This repository is a small, local **retrieval‑augmented generation (RAG)** demo for asking questions over domain documents (e.g., pharma SOPs and safety reports). It:

1. **Ingests** documents from `data/raw/` and writes chunked JSONL records to `data/processed/`.
2. **Embeds** each chunk with a SentenceTransformer model and stores vectors in **ChromaDB**.
3. Exposes a **FastAPI** backend that embeds user questions, retrieves relevant chunks, and asks **Gemini** to generate an answer grounded in the retrieved context.
4. Provides a minimal **React + Vite** frontend to ask questions and inspect the retrieved passages and the constructed prompt.

> Scope note
> - This is a demo/prototype, not production software.
> - LLM outputs can be wrong or hallucinated; always verify using the returned sources.
> - Do not use real PHI / regulated data in this demo.

---

## Repository layout

- `backend/`
  - `app.py` — FastAPI app with `/query`, `/ingest`, `/status`.
  - `requirements.txt` — Python deps.
  - `scripts/`
    - `ingest.py` — extract/clean/chunk docs → JSONL.
    - `embed_index.py` — embed JSONL chunks → upsert into Chroma.
  - `tests/` — a couple of unit tests for ingestion helpers.
  - `chroma_db/` — (optional) local Chroma persistence directory (may exist in your workspace).
  - `.env` — local secrets (do not commit). Must contain `GOOGLE_API_KEY`.
- `frontend/`
  - React + Vite app.
  - `src/api.js` — calls the backend `/query` endpoint.
  - `src/App.jsx` — renders a simple Q&A UI.
- `data/`
  - `raw/` — drop your source documents here (`.txt` and `.pdf` are supported by the current ingest script).
  - `processed/` — generated JSONL chunks (one file per source document).
- `docs/`
  - `architecture.txt` — short high-level diagram.

---

## End-to-end architecture (how a question becomes an answer)

### 1) Ingestion (ETL)
The ingestion script `backend/scripts/ingest.py`:

- reads each file in `data/raw/`
- extracts text
  - `.pdf` via `pdfplumber`
  - `.txt` via standard file read
- cleans text by normalizing whitespace (`clean_text`)
- chunks text with a simple character-window approach (`chunk_text`) using overlap
- writes output as JSON Lines (`.jsonl`) into `data/processed/`

### 2) Embedding + Indexing
The embedding script `backend/scripts/embed_index.py`:

- loads all `data/processed/*.jsonl` records
- computes embeddings with:
  - model: `sentence-transformers/all-MiniLM-L6-v2`
- upserts `{id, document text, metadata, embedding}` into a persistent Chroma collection:
  - collection name: `pharmadoc`

### 3) Query-time retrieval
The API endpoint `POST /query` in `backend/app.py`:

- embeds the user question with the same SentenceTransformer model
- queries Chroma for the top‑`k` closest chunks
- builds a prompt that includes the retrieved context

### 4) Generation
The same endpoint uses Google Gemini via `google-generativeai`:

- env var: `GOOGLE_API_KEY`
- model: `gemini-2.5-flash`

The response includes:

- the final answer text
- the retrieved chunks + metadata + distances
- the exact prompt that was sent to the generator (useful for debugging)

---

## Data contracts (formats you’ll see on disk)

### Raw documents (`data/raw/`)
Current ingest supports:

- `.txt`
- `.pdf`

If you add other formats (e.g., `.docx`), you’ll need to extend `backend/scripts/ingest.py`.

### Processed chunks (`data/processed/*.jsonl`)
Each processed file is a JSONL stream (one JSON object per line). Schema:

```json
{
  "id": "<document_stem>_<chunk_index>",
  "text": "<chunk text>",
  "source": "<original filename>"
}
```

Example:

```json
{"id":"manufacturing_sop_0","text":"Manufacturing Standard Operating Procedure...","source":"manufacturing_sop.txt"}
```

Notes:

- Chunking is currently based on **approximate characters**, not tokens or sentences.
- Overlap is used so answers have some surrounding context.

---

## Backend (FastAPI)

### Dependencies
Backend dependencies are listed in `backend/requirements.txt`. Key libraries:

- `fastapi`, `uvicorn` — API server
- `chromadb` — vector store
- `sentence-transformers` — embeddings
- `google-generativeai` — Gemini client
- `python-dotenv` — load `.env`
- `pdfplumber` — PDF text extraction

### Environment variables
The backend requires a Google API key at startup.

Create or edit `backend/.env`:

```bash
GOOGLE_API_KEY=YOUR_KEY_HERE
```

Important:

- `backend/app.py` raises an error at import time if `GOOGLE_API_KEY` is missing.
- Keep `.env` out of git (this repo’s `backend/.gitignore` already ignores `.env`).

### Running the backend
From the repository root (PowerShell shown):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# run the API (from inside backend/)
uvicorn app:app --reload --port 8000
```

Why run from `backend/`?

- The code uses a relative Chroma persistence path `./chroma_db`. Running from `backend/` ensures the DB is created/loaded at `backend/chroma_db/`.

### API endpoints

#### `GET /status`
Returns collection name + count.

Response shape:

```json
{ "collection": "pharmadoc", "document_count": 123 }
```

#### `POST /query`
Request body:

```json
{ "question": "...", "top_k": 3 }
```

Response shape (high-level):

```json
{
  "question": "...",
  "answer": "...",
  "retrieved": [
    {
      "text": "...",
      "meta": { "source": "file.txt" },
      "distance": 0.1234
    }
  ],
  "prompt": "..."
}
```

Notes:

- `distance` values come from Chroma; lower typically means closer.
- The backend returns the prompt for transparency/debugging.

#### `POST /ingest`
Runs ingestion + embedding scripts via `subprocess`.

Notes:

- This endpoint is **blocking** and intended for demos. For production, you’d use a queue/job runner.
- The scripts ingest from `data/raw/` and write to `data/processed/`.

### CORS / frontend access
CORS is currently configured to allow the Vite dev server origin:

- `http://localhost:5173`

If you run the frontend on a different origin/port, update CORS in `backend/app.py`.

---

## Frontend (React + Vite)

### What it does
The UI is intentionally minimal:

- input field for a question
- calls `POST http://127.0.0.1:8000/query`
- renders:
  - answer
  - retrieved chunk list (source + distance + text)
  - generated prompt

### Running the frontend

```powershell
cd frontend
npm install
npm run dev
```

By default, Vite prints the local URL (commonly `http://localhost:5173`).

### Frontend ↔ backend contract
Frontend sends:

```js
{ question, top_k: 3 }
```

Backend returns `answer`, `retrieved[]`, and `prompt`, all of which are displayed.

---

## Typical workflow (from zero to answering questions)

1) Put docs into `data/raw/` (supported: `.txt`, `.pdf`).

2) Create processed chunks:

```powershell
cd backend
.\.venv\Scripts\activate
python scripts\ingest.py
```

3) Embed + index into Chroma:

```powershell
python scripts\embed_index.py
```

4) Start the API:

```powershell
uvicorn app:app --reload --port 8000
```

5) Start the frontend in a separate terminal:

```powershell
cd frontend
npm run dev
```

6) Ask questions. See `example_queries.md` for examples.

---

## Testing

From `backend/` (with venv activated):

```powershell
pytest
```

What’s covered:

- `clean_text` whitespace normalization
- `chunk_text` overlap behavior

There’s also a small helper script `backend/test_embed.py` that prints how many processed records are loaded.

---

## Troubleshooting

### Backend fails immediately with `GOOGLE_API_KEY environment variable is required`
- Ensure `backend/.env` exists and contains `GOOGLE_API_KEY=...`.
- Restart the server after changing env vars.

### `/query` returns retrieved chunks but the answer says an error
- The backend catches Gemini errors and returns an error string in `answer`.
- Common causes: invalid API key, network issues, quota limits.

### Frontend can’t reach backend
- Ensure backend is running on `http://127.0.0.1:8000`.
- If you changed ports, update `frontend/src/api.js`.

### CORS errors in the browser
- Ensure the frontend is served from `http://localhost:5173`.
- If using a different port/origin, update CORS `allow_origins` in `backend/app.py`.

### Chroma DB is empty (`/status` shows 0 documents)
- Run `python scripts/ingest.py` then `python scripts/embed_index.py` from inside `backend/`.
- Ensure `data/raw/` actually contains supported files.

---

## Extension points (where to modify behavior)

- Chunking strategy: edit `chunk_text` in `backend/scripts/ingest.py` (token-based chunking usually works better).
- Embedding model: change `MODEL_NAME` in `backend/scripts/embed_index.py` and `MODEL = SentenceTransformer(...)` in `backend/app.py`.
- Generator model: change `GENERATOR = genai.GenerativeModel(...)` in `backend/app.py`.
- Returned provenance: add more metadata during ingestion (e.g., page numbers for PDFs) and store it in Chroma metadatas.

---

## Security & compliance notes

- Treat this as a demo. Do not use for clinical decision-making.
- Don’t put real patient data into `data/raw/`.
- Keep `backend/.env` private and rotate keys if they are ever exposed.
