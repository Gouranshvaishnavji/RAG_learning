"""
backend/scripts/embed_index.py
Generate embeddings and save to a local Chroma index (or FAISS).
"""

# pip install sentence-transformers chromadb
from sentence_transformers import SentenceTransformer
import chromadb
from chromadb.config import Settings
import json
from pathlib import Path

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"  # small and fast
MODEL = SentenceTransformer(MODEL_NAME)

DATA_PROCESSED = Path(__file__).resolve().parents[2] / "data" / "processed"

def load_records():
    records = []
    for p in DATA_PROCESSED.glob("*.jsonl"):
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                records.append(json.loads(line))
    return records

def main():
    # Initialize local Chroma client
    client = chromadb.PersistentClient(path="./chroma_db")
    collection = client.get_or_create_collection("pharmadoc")

    records = load_records()
    texts = [r["text"] for r in records]
    ids = [r["id"] for r in records]
    metas = [{"source": r["source"]} for r in records]

    # Compute embeddings
    embeddings = MODEL.encode(texts, show_progress_bar=True, convert_to_numpy=True)

    # Upsert into Chroma
    collection.upsert(ids=ids, documents=texts, metadatas=metas, embeddings=embeddings.tolist())
    # persist is automatic with DB+parquet settings
    print(f"[embed] upserted {len(ids)} vectors")

if __name__ == "__main__":
    main()