"""
backend/app.py
FastAPI backend for PharmaDoc RAG Assistant.

Endpoints:
- POST /upload: upload user docs (txt/pdf), chunk + embed + upsert to Chroma
- POST /query: retrieve relevant chunks and generate an answer
- GET /status: collection stats
- POST /ingest: legacy demo endpoint that runs scripts (blocking)
"""

from __future__ import annotations

import io
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

import chromadb
import google.generativeai as genai
import pdfplumber
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

# Load environment variables from .env file if it exists
load_dotenv()

app = FastAPI(title="PharmaDoc RAG Assistant (demo)")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Frontend origin
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Load model and chroma client once at startup
MODEL = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
CHROMA = chromadb.PersistentClient(path="./chroma_db")
COLLECTION = CHROMA.get_or_create_collection("pharmadoc")

# Configure Google GenAI
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    raise ValueError("GOOGLE_API_KEY environment variable is required")
genai.configure(api_key=GOOGLE_API_KEY)
GENERATOR = genai.GenerativeModel("gemini-2.5-flash")

# Upload limits / controls
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))  # 10MB per file
MAX_FILES_PER_UPLOAD = int(os.getenv("MAX_FILES_PER_UPLOAD", "10"))
ALLOWED_EXTS = {".txt", ".pdf"}


def _clean_text(text: str) -> str:
    # Normalize whitespace and remove repeated newlines
    return re.sub(r"\s+", " ", text).strip()


def _chunk_text(text: str, chunk_size: int = 512, overlap: int = 50) -> list[str]:
    # Chunk text by approximate characters (simple heuristic)
    if chunk_size <= 0:
        raise ValueError("chunk_size must be > 0")
    if overlap < 0:
        raise ValueError("overlap must be >= 0")
    if overlap >= chunk_size:
        raise ValueError("overlap must be < chunk_size")

    start = 0
    chunks: list[str] = []
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        chunks.append(chunk)
        start = end - overlap
    return chunks


def _safe_source_name(filename: str | None) -> str:
    # Prevent path tricks; keep only the basename
    if not filename:
        return "uploaded"
    return Path(filename).name


class QueryRequest(BaseModel):
    question: str
    top_k: int = 3


@app.post("/upload")
async def upload_docs(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    """Upload user docs, chunk+embed them, and upsert into Chroma.

    Supported types: .txt, .pdf
    """

    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status_code=400,
            detail=f"Too many files. Max allowed is {MAX_FILES_PER_UPLOAD}.",
        )

    total_chunks_added = 0
    docs_summary: list[dict[str, Any]] = []

    for f in files:
        source = _safe_source_name(f.filename)
        ext = Path(source).suffix.lower()
        if ext not in ALLOWED_EXTS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTS))}",
            )

        data = await f.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File '{source}' is too large. Max {MAX_UPLOAD_BYTES} bytes.",
            )

        doc_id = uuid.uuid4().hex
        now = int(time.time())

        chunk_ids: list[str] = []
        chunk_texts: list[str] = []
        chunk_metas: list[dict[str, Any]] = []

        def _add_chunk(text: str, page: int) -> None:
            idx = len(chunk_texts)
            chunk_ids.append(f"{doc_id}_{idx}")
            chunk_texts.append(text)
            chunk_metas.append(
                {
                    "source": source,
                    "doc_id": doc_id,
                    "chunk_index": idx,
                    "page": int(page),
                    "uploaded_at": now,
                }
            )

        if ext == ".pdf":
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                for page_num, page in enumerate(pdf.pages, start=1):
                    cleaned = _clean_text(page.extract_text() or "")
                    if not cleaned:
                        continue
                    for chunk in _chunk_text(cleaned):
                        if chunk.strip():
                            _add_chunk(chunk, page=page_num)
        else:
            cleaned = _clean_text(data.decode("utf-8", errors="replace"))
            if cleaned:
                for chunk in _chunk_text(cleaned):
                    if chunk.strip():
                        _add_chunk(chunk, page=1)

        if chunk_texts:
            embeddings = MODEL.encode(chunk_texts, convert_to_numpy=True)
            COLLECTION.upsert(
                ids=chunk_ids,
                documents=chunk_texts,
                metadatas=chunk_metas,
                embeddings=embeddings.tolist(),
            )

        docs_summary.append(
            {
                "source": source,
                "doc_id": doc_id,
                "chunks_added": len(chunk_texts),
            }
        )
        total_chunks_added += len(chunk_texts)

    return {
        "status": "ok",
        "documents": docs_summary,
        "total_chunks_added": total_chunks_added,
        "document_count": COLLECTION.count(),
    }


@app.post("/query")
def query_qa(req: QueryRequest):
    # 1) Embed the user question
    q_emb = MODEL.encode([req.question])[0].tolist()
    # 2) Query vector DB
    results = COLLECTION.query(query_embeddings=[q_emb], n_results=req.top_k, include=["documents","metadatas","distances"])
    ids = results.get("ids", [[]])[0]
    docs = results["documents"][0]
    metadatas = results["metadatas"][0]
    distances = results["distances"][0]

    # 3) Construct a prompt optimized for Gemini
    context = "\n\n---\n\n".join(docs)
    prompt = f"""You are a helpful assistant specializing in pharmaceutical documents. Use the provided context to answer the user's question accurately and concisely.

Context from documents:
{context}

Question: {req.question}

Please provide a clear, evidence-based answer citing relevant sources when possible."""

    # 4) Generate answer using Google Gemini
    try:
        response = GENERATOR.generate_content(prompt)
        answer = response.text.strip()
    except Exception as e:
        answer = f"Error generating response: {str(e)}"

    return {"question": req.question, "answer": answer, "retrieved": [{"id": cid, "text": d, "meta": m, "distance": float(dist)} for cid,d,m,dist in zip(ids, docs, metadatas, distances)], "prompt": prompt}

@app.post("/ingest")
def trigger_ingest():
    # For demo: run the ingest script (simple but blocking — for production use a queue or DAG)
    import subprocess
    import sys

    backend_dir = Path(__file__).resolve().parent
    ingest_path = backend_dir / "scripts" / "ingest.py"
    embed_path = backend_dir / "scripts" / "embed_index.py"

    subprocess.run([sys.executable, str(ingest_path)], check=False)
    subprocess.run([sys.executable, str(embed_path)], check=False)
    return {"status": "ingest_started"}

@app.get("/status")
def get_status():
    count = COLLECTION.count()
    return {"collection": "pharmadoc", "document_count": count}