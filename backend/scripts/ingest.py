"""
backend/scripts/ingest.py
Extract → Transform → Load (ETL) for simple document ingestion.
"""

# pip install pandas pdfplumber
# import os
import json
import re
from pathlib import Path
import pdfplumber

DATA_RAW = Path(__file__).resolve().parents[2] / "data" / "raw"
DATA_PROCESSED = Path(__file__).resolve().parents[2] / "data" / "processed"
DATA_PROCESSED.mkdir(parents=True, exist_ok=True)

def extract_text_from_pdf(path: Path) -> str:
    # our basic PDF text extraction
    text_parts = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            text_parts.append(page.extract_text() or "")
    return "\n".join(text_parts)

def clean_text(text: str) -> str:
    # normalize whitespace and remove repeated newlines
    text = re.sub(r"\s+", " ", text).strip()
    return text

def chunk_text(text: str, chunk_size: int = 512, overlap: int = 50):
    # Chunk text by approximate characters (simple heuristic)
    start = 0
    chunks = []
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        chunks.append(chunk)
        start = end - overlap
    return chunks

def ingest_all():
    # Walk raw folder and process each file
    for path in DATA_RAW.iterdir():
        if path.suffix.lower() in [".pdf", ".txt"]:
            if path.suffix.lower() == ".pdf":
                raw = extract_text_from_pdf(path)
            else:
                raw = path.read_text(encoding="utf-8")
            cleaned = clean_text(raw)
            chunks = chunk_text(cleaned)
            # write chunks as JSONL for the embedding step
            out_path = DATA_PROCESSED / f"{path.stem}.jsonl"
            with open(out_path, "w", encoding="utf-8") as f:
                for i, chunk in enumerate(chunks):
                    record = {"id": f"{path.stem}_{i}", "text": chunk, "source": path.name}
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"[ingest] wrote {out_path} ({len(chunks)} chunks)")

if __name__ == "__main__":
    ingest_all()