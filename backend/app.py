"""
backend/app.py
Minimal FastAPI app exposing /ingest and /query endpoints.
"""

# pip install fastapi uvicorn chromadb sentence-transformers pydantic google-generativeai
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer
from google import genai
import os
from dotenv import load_dotenv
from huggingface_hub import login

# Load environment variables from .env file if it exists
load_dotenv()
hf_token = os.getenv("HF_TOKEN")
if hf_token:
    login(token=hf_token)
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

client = genai.Client(api_key=GOOGLE_API_KEY)

class QueryRequest(BaseModel):
    question: str
    top_k: int = 3

@app.post("/query")
def query_qa(req: QueryRequest):
    # 1) Embed the user question
    q_emb = MODEL.encode([req.question])[0].tolist()
    # 2) Query vector DB
    results = COLLECTION.query(query_embeddings=[q_emb], n_results=req.top_k, include=["documents","metadatas","distances"])
    docs = results["documents"][0]
    if not docs:
        raise HTTPException(status_code=404, detail="No relevant documents found.")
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
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )

        answer = response.text
    except Exception as e:
        answer = f"Error generating response: {str(e)}"

    return {"question": req.question, "answer": answer, "retrieved": [{"text": d, "meta": m, "distance": float(dist)} for d,m,dist in zip(docs, metadatas, distances)], "prompt": prompt}

@app.post("/ingest")
def trigger_ingest():
    # For demo: run the ingest script (simple but blocking — for production use a queue or DAG)
    import subprocess, sys
    subprocess.run([sys.executable, "scripts/ingest.py"])
    subprocess.run([sys.executable, "scripts/embed_index.py"])
    return {"status": "ingest_started"}

@app.get("/status")
def get_status():
    count = COLLECTION.count()
    return {"collection": "pharmadoc", "document_count": count}