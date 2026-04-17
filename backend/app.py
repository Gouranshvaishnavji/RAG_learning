"""Adaptive study platform backend.

This service turns uploaded PDFs/TXT files into per-user semantic knowledge,
builds learning paths, tracks profile + progress, and acts like a mentor.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

import chromadb
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from pydantic import BaseModel, EmailStr, Field
import pdfplumber
from sentence_transformers import SentenceTransformer

# Load environment variables from .env in backend folder.
load_dotenv(dotenv_path=Path(__file__).with_name(".env"))

app = FastAPI(title="MentorFlow AI Study Platform")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "study_state.json"
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
MAX_FILES_PER_UPLOAD = int(os.getenv("MAX_FILES_PER_UPLOAD", "10"))
ALLOWED_EXTS = {".txt", ".pdf"}
STOPWORDS = {
    "about", "after", "again", "against", "before", "below", "between", "because",
    "being", "could", "during", "every", "first", "found", "from", "their", "there",
    "these", "those", "where", "which", "while", "would", "through", "study", "chapter",
    "topic", "concept", "document", "section", "should", "this", "that", "with", "without",
    "what", "when", "your", "have", "into", "been", "also", "than", "some", "many",
}

# Models and external clients
MODEL = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
CHROMA = chromadb.PersistentClient(path=str(BASE_DIR / "chroma_db"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("Set GEMINI_API_KEY (or GOOGLE_API_KEY) in backend/.env")
GENAI_CLIENT = genai.Client(api_key=GEMINI_API_KEY)
GENAI_MODEL = os.getenv("GENAI_MODEL", "gemini-2.5-flash")

STATE_LOCK = threading.RLock()


class AuthSignupRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=6, max_length=200)
    goals: str = ""
    preferred_learning_style: str = "mixed"
    pace: Literal["slow", "balanced", "fast"] = "balanced"


class AuthLoginRequest(BaseModel):
    email: EmailStr
    password: str


class LearningProfileUpdate(BaseModel):
    goals: str | None = None
    strengths: list[str] | None = None
    weaknesses: list[str] | None = None
    pace: Literal["slow", "balanced", "fast"] | None = None
    preferred_learning_style: str | None = None
    preferred_modes: list[str] | None = None


class QueryRequest(BaseModel):
    user_id: str = "guest"
    question: str
    top_k: int = 5
    section: str | None = None
    mode: Literal["auto", "summarization", "deep_explanation", "revision", "testing", "interview", "qa"] = "auto"
    summary_style: Literal["short", "detailed", "visual"] = "detailed"
    quiz_type: Literal["mcq", "subjective", "flashcards"] = "mcq"
    difficulty: Literal["adaptive", "easy", "medium", "hard"] = "adaptive"
    revision_requested: bool = False


class PlanRequest(BaseModel):
    user_id: str
    goal: str
    days: int = Field(ge=1, le=120)
    hours_per_day: float = Field(ge=0.5, le=12)
    cadence: Literal["daily", "weekly"] = "daily"


class FeedbackRequest(BaseModel):
    user_id: str
    topic: str
    score: float = Field(ge=0)
    out_of: float = Field(gt=0)
    skipped_topics: list[str] = Field(default_factory=list)
    repeated_questions: list[str] = Field(default_factory=list)


class QuizGenerateRequest(BaseModel):
    user_id: str
    topic: str = Field(min_length=2, max_length=200)
    quiz_type: Literal["mcq", "subjective", "flashcards"] = "mcq"
    difficulty: Literal["easy", "medium", "hard", "adaptive"] = "adaptive"
    num_questions: int = Field(default=5, ge=1, le=10)


class QuizEvaluateRequest(BaseModel):
    user_id: str
    topic: str = Field(min_length=2, max_length=200)
    quiz: list[dict[str, Any]]
    answers: list[str]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_date() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _hash_password(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _default_state() -> dict[str, Any]:
    return {
        "users": {},
        "auth_sessions": {},
        "profiles": {},
        "docs": {},
        "sessions": {},
        "performance": {},
        "study_plans": {},
    }


def _load_state() -> dict[str, Any]:
    with STATE_LOCK:
        if not STATE_PATH.exists():
            state = _default_state()
            STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
            return state
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            backup = STATE_PATH.with_suffix(".broken.json")
            backup.write_text(STATE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            state = _default_state()
            STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
            return state


def _save_state(state: dict[str, Any]) -> None:
    with STATE_LOCK:
        STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _issue_auth_session(state: dict[str, Any], user_id: str) -> str:
    token = uuid.uuid4().hex + uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=30)
    state.setdefault("auth_sessions", {})[token] = {
        "user_id": user_id,
        "created_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
    }
    return token


def _parse_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authorization must be Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Empty auth token")
    return token


def _auth_user_id(state: dict[str, Any], authorization: str | None) -> str:
    token = _parse_bearer_token(authorization)
    session = state.get("auth_sessions", {}).get(token)
    if not session:
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    try:
        expires_at = datetime.fromisoformat(session.get("expires_at", ""))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid session metadata") from exc

    if datetime.now(timezone.utc) >= expires_at:
        state.get("auth_sessions", {}).pop(token, None)
        _save_state(state)
        raise HTTPException(status_code=401, detail="Session expired")

    return session.get("user_id", "")


def _assert_user_scope(state: dict[str, Any], authorization: str | None, user_id: str) -> str:
    auth_user = _auth_user_id(state, authorization)
    if auth_user != user_id:
        raise HTTPException(status_code=403, detail="Forbidden for this user scope")
    return auth_user


def _safe_source_name(filename: str | None) -> str:
    if not filename:
        return "uploaded"
    return Path(filename).name


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _chunk_text(text: str, chunk_size: int = 1000, overlap: int = 120) -> list[str]:
    if not text.strip():
        return []
    if overlap >= chunk_size:
        overlap = max(0, chunk_size // 5)

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def _extract_sections(raw_text: str) -> list[dict[str, str]]:
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    def _looks_like_heading(line: str) -> bool:
        lower = line.lower()
        if lower.startswith("chapter ") or lower.startswith("unit ") or lower.startswith("section "):
            return True
        return bool(re.match(r"^\d+(\.\d+)?\s+[A-Z]", line))

    sections: list[dict[str, str]] = []
    current_title = "Overview"
    current_lines: list[str] = []

    for ln in lines:
        if _looks_like_heading(ln) and len(current_lines) >= 3:
            sections.append({"title": current_title, "text": "\n".join(current_lines)})
            current_title = ln[:120]
            current_lines = []
        else:
            current_lines.append(ln)

    if current_lines:
        sections.append({"title": current_title, "text": "\n".join(current_lines)})

    if not sections:
        return [{"title": "Overview", "text": raw_text}]
    return sections


def _extract_concepts(text: str, max_items: int = 8) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text.lower())
    freq: dict[str, int] = {}
    for w in words:
        if w in STOPWORDS:
            continue
        freq[w] = freq.get(w, 0) + 1
    concepts = sorted(freq.items(), key=lambda item: item[1], reverse=True)
    return [k for k, _ in concepts[:max_items]]


def _sanitize_user_id(user_id: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", user_id).lower()
    return cleaned[:50] or "guest"


def _user_collection(user_id: str):
    return CHROMA.get_or_create_collection(f"study_{_sanitize_user_id(user_id)}")


def _ensure_user_exists(state: dict[str, Any], user_id: str) -> None:
    if user_id in state["users"]:
        return
    state["users"][user_id] = {
        "id": user_id,
        "name": "Guest",
        "email": f"{user_id}@local",
        "password_hash": "",
        "created_at": _now_iso(),
    }
    state["profiles"][user_id] = {
        "user_id": user_id,
        "goals": "Understand uploaded material with confidence",
        "strengths": [],
        "weaknesses": [],
        "pace": "balanced",
        "preferred_learning_style": "mixed",
        "preferred_modes": ["deep_focus", "2min_revision"],
        "known_concepts": [],
        "weak_concepts": {},
        "study_streak": 0,
        "xp": 0,
        "mastery_by_topic": {},
        "last_active": _now_iso(),
        "last_study_date": "",
        "total_sessions": 0,
    }
    state["docs"][user_id] = []
    state["sessions"][user_id] = []
    state["performance"][user_id] = {
        "quiz_history": [],
        "generated_quizzes": [],
        "skipped_topics": [],
        "repeated_questions": [],
    }
    state["study_plans"][user_id] = []


def _infer_intent(question: str, forced_mode: str = "auto") -> dict[str, str]:
    if forced_mode != "auto":
        return {
            "intent": forced_mode,
            "difficulty_signal": "adaptive",
            "goal_signal": "custom",
        }

    q = question.lower()

    intent_hits: list[str] = []
    if any(t in q for t in ["summary", "summarize", "tldr", "short notes"]):
        intent_hits.append("summarization")
    if any(t in q for t in ["explain", "deep", "in depth", "why", "how", "technical"]):
        intent_hits.append("deep_explanation")
    if any(t in q for t in ["revise", "revision", "quick recap", "refresh", "quickly"]):
        intent_hits.append("revision")
    if any(t in q for t in ["quiz", "test", "mcq", "flashcard", "practice questions", "test me"]):
        intent_hits.append("testing")
    if any(t in q for t in ["interview", "viva", "mock interview"]):
        intent_hits.append("interview")

    priority = ["testing", "interview", "revision", "deep_explanation", "summarization"]
    intent = next((x for x in priority if x in intent_hits), "qa")

    difficulty_signal = "adaptive"
    if any(t in q for t in ["simple", "simply", "easy", "beginner", "basic", "like i am five"]):
        difficulty_signal = "easy"
    elif any(t in q for t in ["advanced", "rigorous", "hard", "challenging", "technical"]):
        difficulty_signal = "hard"

    goal_signal = "understanding"
    if any(t in q for t in ["exam", "test", "score", "marks"]):
        goal_signal = "exam"
    elif any(t in q for t in ["interview", "job", "placement"]):
        goal_signal = "interview"

    return {
        "intent": intent,
        "difficulty_signal": difficulty_signal,
        "goal_signal": goal_signal,
        "secondary_intents": [x for x in intent_hits if x != intent],
    }


def _recent_session_summary(state: dict[str, Any], user_id: str) -> str:
    sessions = state.get("sessions", {}).get(user_id, [])[-3:]
    if not sessions:
        return "No recent sessions."
    lines = []
    for s in sessions:
        lines.append(f"- intent={s.get('intent')} | q={s.get('question', '')[:70]}")
    return "\n".join(lines)


def _build_mentor_prompt(
    state: dict[str, Any],
    req: QueryRequest,
    profile: dict[str, Any],
    context_docs: list[str],
    metadatas: list[dict[str, Any]],
    intent: dict[str, str],
) -> str:
    context_text = "\n\n---\n\n".join(context_docs) if context_docs else "No user material retrieved."
    known = ", ".join(profile.get("known_concepts", [])[:10]) or "None"
    weak = ", ".join(list(profile.get("weak_concepts", {}).keys())[:10]) or "None"

    sources = []
    for md in metadatas[:10]:
        sources.append(f"- {md.get('source', 'unknown')} | chapter: {md.get('chapter', 'N/A')} | page: {md.get('page', 'N/A')}")
    source_block = "\n".join(sources) if sources else "- None"
    recent_summary = _recent_session_summary(state, req.user_id)

    return f"""You are MentorFlow, a proactive AI study mentor.

STUDENT PROFILE
- Goals: {profile.get('goals', '')}
- Pace: {profile.get('pace', 'balanced')}
- Preferred style: {profile.get('preferred_learning_style', 'mixed')}
- Known concepts: {known}
- Weak concepts: {weak}

REQUEST INTENT
- Inferred intent: {intent['intent']}
- Difficulty signal: {req.difficulty if req.difficulty != 'adaptive' else intent['difficulty_signal']}
- Goal signal: {intent['goal_signal']}
- Summary style: {req.summary_style}
- Quiz type: {req.quiz_type}

SESSION CONTINUITY
{recent_summary}

BEHAVIOR RULES
1. Ground answers in user material when relevant. Cite source names and chapter/page.
2. Be mentor-like, not passive: suggest next step + one reinforcement question.
3. Layer explanations in this order unless user asks otherwise:
   - Simple analogy
   - Technical explanation
   - Real-world use case
4. If revision mode, prioritize weak concepts and concise memory anchors.
5. If testing mode, output exactly:
   - 5 questions for {req.quiz_type}
   - answer key
   - scoring rubric
6. If interview mode, output:
   - warm-up question
   - 5 core interview questions
   - ideal answer points
   - follow-up probes
7. Avoid repeating known concepts unless needed for continuity.
8. Always respond with these exact headings:
    Analogy Layer:
    Technical Explanation:
    Real-world Use Case:
    Next Best Step:

AVAILABLE SOURCES
{source_block}

RETRIEVED CONTEXT
{context_text}

USER QUESTION
{req.question}
"""


def _llm_generate(prompt: str) -> str:
    response = GENAI_CLIENT.models.generate_content(model=GENAI_MODEL, contents=prompt)
    return (response.text or "").strip()


def _ensure_layered_answer(answer: str) -> str:
    low = answer.lower()
    has_analogy = "analogy layer:" in low
    has_technical = "technical explanation:" in low
    has_real = "real-world use case:" in low or "real world use case:" in low
    has_next = "next best step:" in low

    if has_analogy and has_technical and has_real and has_next:
        return answer

    base = answer.strip() or "I could not produce a complete response."
    analogy = "Think of this like building a map: we first create landmarks, then connect them to navigate quickly."
    technical = base
    real = "In practice, this helps you move from memorizing facts to applying concepts under exam/interview constraints."
    next_step = "Try a 2-minute recall test now: explain the concept in 3 bullet points without looking."
    return (
        f"Analogy Layer:\n{analogy}\n\n"
        f"Technical Explanation:\n{technical}\n\n"
        f"Real-world Use Case:\n{real}\n\n"
        f"Next Best Step:\n{next_step}"
    )


def _topic_from_question(question: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", question.lower()) if w not in STOPWORDS]
    if not words:
        return "general"
    return " ".join(words[:3])


def _rebalance_plan_for_weak_topics(state: dict[str, Any], user_id: str) -> None:
    plan_obj = state.get("study_plans", {}).get(user_id)
    if not isinstance(plan_obj, dict) or not plan_obj.get("plan"):
        return

    weak = state["profiles"][user_id].get("weak_concepts", {})
    weak_sorted = sorted(weak.items(), key=lambda kv: kv[1].get("mastery", 1.0))
    weak_topics = [k for k, _ in weak_sorted[:3]]
    if not weak_topics:
        return

    for day in plan_obj.get("plan", [])[:3]:
        tasks = day.get("tasks", [])
        if not tasks:
            continue
        topic = weak_topics[(day.get("day", 1) - 1) % len(weak_topics)]
        tasks.insert(
            0,
            {
                "topic": topic,
                "chapter": "Revision",
                "source": "adaptive_engine",
                "focus_minutes": 12,
                "mode": "2-minute revision",
                "micro_tasks": [
                    "Recall from memory",
                    "One analogy summary",
                    "One challenge question",
                ],
            },
        )


def _record_session(state: dict[str, Any], user_id: str, req: QueryRequest, intent: dict[str, str], result_text: str) -> None:
    sessions = state["sessions"].setdefault(user_id, [])
    sessions.append(
        {
            "at": _now_iso(),
            "question": req.question,
            "intent": intent["intent"],
            "difficulty_signal": intent["difficulty_signal"],
            "section": req.section,
            "answer_preview": result_text[:300],
        }
    )
    if len(sessions) > 200:
        del sessions[:-200]

    profile = state["profiles"][user_id]
    profile["last_active"] = _now_iso()
    profile["total_sessions"] = int(profile.get("total_sessions", 0)) + 1

    today = _today_date()
    if profile.get("last_study_date") != today:
        # Increment streak only if previous date was yesterday.
        prev = profile.get("last_study_date")
        if prev:
            prev_date = datetime.fromisoformat(prev)
            if (datetime.now() - prev_date).days <= 1:
                profile["study_streak"] = int(profile.get("study_streak", 0)) + 1
            else:
                profile["study_streak"] = 1
        else:
            profile["study_streak"] = 1
        profile["last_study_date"] = today
    profile["xp"] = int(profile.get("xp", 0)) + 5


def _aggregate_modules(user_docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    modules: list[dict[str, Any]] = []
    for doc in user_docs:
        source = doc.get("source", "unknown")
        for mod in doc.get("modules", []):
            modules.append(
                {
                    "source": source,
                    "chapter": mod.get("chapter", "Overview"),
                    "topic": mod.get("topic", mod.get("chapter", "Overview")),
                    "concepts": mod.get("concepts", []),
                    "estimated_minutes": mod.get("estimated_minutes", 20),
                }
            )
    return modules


def _build_study_plan(modules: list[dict[str, Any]], goal: str, days: int, hours_per_day: float, cadence: str) -> list[dict[str, Any]]:
    if not modules:
        modules = [{
            "source": "general",
            "chapter": "Foundation",
            "topic": "Core ideas",
            "concepts": [],
            "estimated_minutes": 25,
        }]

    total_minutes = int(hours_per_day * 60)
    plan: list[dict[str, Any]] = []

    idx = 0
    for day in range(1, days + 1):
        slots = []
        consumed = 0
        while consumed < total_minutes and idx < len(modules) * 4:
            mod = modules[idx % len(modules)]
            block = min(max(mod["estimated_minutes"], 15), 50)
            if consumed + block > total_minutes:
                break
            slots.append(
                {
                    "topic": mod["topic"],
                    "chapter": mod["chapter"],
                    "source": mod["source"],
                    "focus_minutes": block,
                    "mode": "deep focus" if block >= 30 else "2-minute revision",
                    "micro_tasks": [
                        "Read actively and annotate",
                        "Write 3 key takeaways",
                        "Self-test with one question",
                    ],
                }
            )
            consumed += block
            idx += 1

        plan.append(
            {
                "day": day,
                "goal": goal,
                "cadence": cadence,
                "total_minutes": consumed,
                "tasks": slots,
            }
        )
    return plan


def _extract_json_block(text: str) -> str:
    start_obj = text.find("{")
    start_arr = text.find("[")
    starts = [x for x in [start_obj, start_arr] if x != -1]
    if not starts:
        return text.strip()
    start = min(starts)

    end_obj = text.rfind("}")
    end_arr = text.rfind("]")
    end = max(end_obj, end_arr)
    if end == -1 or end < start:
        return text[start:].strip()
    return text[start : end + 1].strip()


def _fallback_quiz(topic: str, quiz_type: str, num_questions: int) -> list[dict[str, Any]]:
    if quiz_type == "subjective":
        return [
            {
                "id": i + 1,
                "type": "subjective",
                "question": f"Explain {topic} concept #{i + 1} in your own words.",
                "answer": "A strong answer defines the idea, explains why it matters, and gives an example.",
            }
            for i in range(num_questions)
        ]

    if quiz_type == "flashcards":
        return [
            {
                "id": i + 1,
                "type": "flashcards",
                "question": f"Flashcard #{i + 1}: What is one key fact about {topic}?",
                "answer": f"Key fact #{i + 1} about {topic}.",
            }
            for i in range(num_questions)
        ]

    return [
        {
            "id": i + 1,
            "type": "mcq",
            "question": f"Which option best describes {topic} concept #{i + 1}?",
            "options": ["A", "B", "C", "D"],
            "answer": "A",
            "explanation": "Option A is selected as fallback when structured generation is unavailable.",
        }
        for i in range(num_questions)
    ]


def _dedup_questions(items: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        q = str(item.get("question", "")).strip().lower()
        if not q or q in seen:
            continue
        seen.add(q)
        out.append(item)
        if len(out) >= limit:
            break
    return out


@app.post("/auth/signup")
def signup(req: AuthSignupRequest):
    state = _load_state()

    email = req.email.strip().lower()
    existing = [u for u in state["users"].values() if u.get("email", "").lower() == email]
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")

    user_id = uuid.uuid4().hex[:12]
    state["users"][user_id] = {
        "id": user_id,
        "name": req.name.strip(),
        "email": email,
        "password_hash": _hash_password(req.password),
        "created_at": _now_iso(),
    }
    state["profiles"][user_id] = {
        "user_id": user_id,
        "goals": req.goals or "Build mastery from uploaded material",
        "strengths": [],
        "weaknesses": [],
        "pace": req.pace,
        "preferred_learning_style": req.preferred_learning_style,
        "preferred_modes": ["deep_focus", "2min_revision"],
        "known_concepts": [],
        "weak_concepts": {},
        "study_streak": 0,
        "xp": 0,
        "mastery_by_topic": {},
        "last_active": _now_iso(),
        "last_study_date": "",
        "total_sessions": 0,
    }
    state["docs"][user_id] = []
    state["sessions"][user_id] = []
    state["performance"][user_id] = {
        "quiz_history": [],
        "generated_quizzes": [],
        "skipped_topics": [],
        "repeated_questions": [],
    }
    state["study_plans"][user_id] = []

    token = _issue_auth_session(state, user_id)
    _save_state(state)
    return {
        "status": "ok",
        "token": token,
        "user": {"id": user_id, "name": req.name, "email": email},
        "profile": state["profiles"][user_id],
    }


@app.post("/auth/login")
def login(req: AuthLoginRequest):
    state = _load_state()
    email = req.email.strip().lower()
    password_hash = _hash_password(req.password)

    for user_id, user in state["users"].items():
        if user.get("email", "").lower() == email and user.get("password_hash", "") == password_hash:
            token = _issue_auth_session(state, user_id)
            _save_state(state)
            return {
                "status": "ok",
                "token": token,
                "user": {"id": user_id, "name": user.get("name", ""), "email": user.get("email", "")},
                "profile": state["profiles"].get(user_id, {}),
            }
    raise HTTPException(status_code=401, detail="Invalid credentials")


@app.get("/profile/{user_id}")
def get_profile(user_id: str, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    _assert_user_scope(state, authorization, user_id)
    _ensure_user_exists(state, user_id)
    _save_state(state)
    return {
        "user": state["users"][user_id],
        "profile": state["profiles"][user_id],
        "docs_uploaded": len(state["docs"].get(user_id, [])),
        "sessions": len(state["sessions"].get(user_id, [])),
    }


@app.put("/profile/{user_id}")
def update_profile(user_id: str, req: LearningProfileUpdate, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    _assert_user_scope(state, authorization, user_id)
    _ensure_user_exists(state, user_id)

    profile = state["profiles"][user_id]
    patch = req.model_dump(exclude_none=True)
    profile.update(patch)
    profile["last_active"] = _now_iso()

    _save_state(state)
    return {"status": "ok", "profile": profile}


@app.post("/upload")
async def upload_docs(
    files: Annotated[list[UploadFile], File(...)],
    user_id: Annotated[str | None, Form()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Upload documents and semantically index them per user."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(status_code=400, detail=f"Too many files. Max is {MAX_FILES_PER_UPLOAD}.")

    state = _load_state()
    auth_user = _auth_user_id(state, authorization)
    if user_id and user_id != auth_user:
        raise HTTPException(status_code=403, detail="Cannot upload for another user")
    user_id = auth_user

    _ensure_user_exists(state, user_id)

    user_collection = _user_collection(user_id)

    total_chunks_added = 0
    docs_summary: list[dict[str, Any]] = []
    failed_files: list[dict[str, Any]] = []
    duplicates_skipped = 0

    for f in files:
        source = _safe_source_name(f.filename)
        ext = Path(source).suffix.lower()
        if ext not in ALLOWED_EXTS:
            failed_files.append({"source": source, "reason": f"Unsupported file type: {ext}"})
            continue

        blob = await f.read()
        if len(blob) > MAX_UPLOAD_BYTES:
            failed_files.append({"source": source, "reason": f"File too large (>{MAX_UPLOAD_BYTES} bytes)"})
            continue

        file_hash = hashlib.sha256(blob).hexdigest()
        if any(d.get("file_hash") == file_hash for d in state["docs"][user_id]):
            docs_summary.append({"source": source, "doc_id": None, "chunks_added": 0, "skipped": "duplicate"})
            duplicates_skipped += 1
            continue

        doc_id = uuid.uuid4().hex
        now_ts = int(time.time())

        per_page_sections: list[tuple[int, str, str]] = []

        if ext == ".pdf":
            try:
                with pdfplumber.open(io.BytesIO(blob)) as pdf:
                    for page_num, page in enumerate(pdf.pages, start=1):
                        page_text = page.extract_text() or ""
                        if not page_text.strip():
                            continue
                        secs = _extract_sections(page_text)
                        for sec in secs:
                            cleaned = _clean_text(sec["text"])
                            if cleaned:
                                per_page_sections.append((page_num, sec["title"], cleaned))
            except Exception as exc:
                failed_files.append({"source": source, "reason": f"Corrupted or unreadable PDF: {exc}"})
                continue
        else:
            text = blob.decode("utf-8", errors="replace")
            secs = _extract_sections(text)
            for sec in secs:
                cleaned = _clean_text(sec["text"])
                if cleaned:
                    per_page_sections.append((1, sec["title"], cleaned))

        if not per_page_sections:
            failed_files.append({"source": source, "reason": "No extractable text found"})
            continue

        chunk_ids: list[str] = []
        chunk_texts: list[str] = []
        chunk_metas: list[dict[str, Any]] = []

        modules: list[dict[str, Any]] = []
        all_doc_concepts: list[str] = []

        for page_num, chapter_title, section_text in per_page_sections:
            section_concepts = _extract_concepts(section_text, max_items=8)
            all_doc_concepts.extend(section_concepts)
            modules.append(
                {
                    "chapter": chapter_title,
                    "topic": chapter_title,
                    "concepts": section_concepts,
                    "estimated_minutes": max(15, min(45, len(section_text) // 80)),
                }
            )

            for chunk in _chunk_text(section_text):
                if not chunk.strip():
                    continue
                idx = len(chunk_texts)
                chunk_ids.append(f"{doc_id}_{idx}")
                chunk_texts.append(chunk)
                chunk_metas.append(
                    {
                        "user_id": user_id,
                        "source": source,
                        "doc_id": doc_id,
                        "chunk_index": idx,
                        "page": int(page_num),
                        "chapter": chapter_title[:120],
                        "uploaded_at": now_ts,
                    }
                )

        if chunk_texts:
            embeddings = MODEL.encode(chunk_texts, convert_to_numpy=True)
            user_collection.upsert(
                ids=chunk_ids,
                documents=chunk_texts,
                metadatas=chunk_metas,
                embeddings=embeddings.tolist(),
            )

        all_doc_concepts_unique = list(dict.fromkeys(all_doc_concepts))[:40]
        state["docs"][user_id].append(
            {
                "doc_id": doc_id,
                "source": source,
                "file_hash": file_hash,
                "uploaded_at": _now_iso(),
                "chunks": len(chunk_texts),
                "modules": modules,
                "concepts": all_doc_concepts_unique,
            }
        )

        docs_summary.append({"source": source, "doc_id": doc_id, "chunks_added": len(chunk_texts)})
        total_chunks_added += len(chunk_texts)

    if total_chunks_added == 0 and not duplicates_skipped:
        reason = failed_files[0]["reason"] if failed_files else "No documents were indexed"
        raise HTTPException(status_code=400, detail=reason)

    profile = state["profiles"][user_id]
    known_concepts = profile.get("known_concepts", [])
    for d in state["docs"][user_id][-len(docs_summary):]:
        for c in d.get("concepts", [])[:8]:
            if c not in known_concepts:
                known_concepts.append(c)
    profile["known_concepts"] = known_concepts[:120]
    profile["xp"] = int(profile.get("xp", 0)) + (total_chunks_added // 2)

    _save_state(state)
    return {
        "status": "ok",
        "user_id": user_id,
        "documents": docs_summary,
        "failed_files": failed_files,
        "duplicates_skipped": duplicates_skipped,
        "total_chunks_added": total_chunks_added,
        "document_count": user_collection.count(),
        "learning_path_modules": _aggregate_modules(state["docs"][user_id])[:30],
    }


@app.post("/query")
def query_mentor(req: QueryRequest, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    auth_user = _auth_user_id(state, authorization)
    if req.user_id != "guest" and req.user_id != auth_user:
        raise HTTPException(status_code=403, detail="Cannot query another user's index")
    req.user_id = auth_user
    _ensure_user_exists(state, req.user_id)

    collection = _user_collection(req.user_id)
    query_embedding = MODEL.encode([req.question])[0].tolist()

    query_kwargs: dict[str, Any] = {
        "query_embeddings": [query_embedding],
        "n_results": max(1, min(12, req.top_k)),
        "include": ["documents", "metadatas", "distances"],
    }
    if req.section:
        query_kwargs["where"] = {"chapter": req.section}

    results = collection.query(**query_kwargs)
    docs = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]
    ids = results.get("ids", [[]])[0]

    intent = _infer_intent(req.question, req.mode)
    profile = state["profiles"][req.user_id]
    prompt = _build_mentor_prompt(state, req, profile, docs, metadatas, intent)
    top_distance = float(distances[0]) if distances else 9.9
    insufficient_context = (not docs) or (top_distance > 1.35)

    try:
        if insufficient_context:
            answer = (
                "Analogy Layer:\n"
                "Learning without source material is like solving a puzzle with missing pieces.\n\n"
                "Technical Explanation:\n"
                "I cannot confidently ground this in your uploaded materials. Upload relevant sections or refine the question with chapter context.\n\n"
                "Real-world Use Case:\n"
                "In exam prep, this prevents false confidence from unsupported answers.\n\n"
                "Next Best Step:\n"
                "Ask with a section reference (e.g., 'Chapter 2 scheduling') or upload the missing content first."
            )
        else:
            answer = _ensure_layered_answer(_llm_generate(prompt))
    except Exception as exc:
        answer = f"Error generating mentor response: {exc}"

    _record_session(state, req.user_id, req, intent, answer)
    _save_state(state)

    return {
        "user_id": req.user_id,
        "question": req.question,
        "intent": intent,
        "answer": answer,
        "grounded": not insufficient_context,
        "top_distance": top_distance,
        "retrieved": [
            {
                "id": cid,
                "text": doc,
                "meta": md,
                "distance": float(dist),
            }
            for cid, doc, md, dist in zip(ids, docs, metadatas, distances)
        ],
        "mentor_next_step": "Would you like a 2-minute revision or a deeper drill-down for this topic?",
        "prompt": prompt,
    }


@app.post("/quiz/generate")
def generate_quiz(req: QuizGenerateRequest, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    auth_user = _auth_user_id(state, authorization)
    if req.user_id != auth_user:
        raise HTTPException(status_code=403, detail="Cannot generate quiz for another user")
    _ensure_user_exists(state, req.user_id)

    collection = _user_collection(req.user_id)
    q_emb = MODEL.encode([req.topic])[0].tolist()
    results = collection.query(
        query_embeddings=[q_emb],
        n_results=max(3, min(10, req.num_questions * 2)),
        include=["documents", "metadatas", "distances"],
    )
    docs = results.get("documents", [[]])[0]

    context = "\n\n---\n\n".join(docs[:8]) if docs else ""
    prompt = f"""
Create a {req.quiz_type} quiz with {req.num_questions} questions on topic: {req.topic}.
Difficulty: {req.difficulty}.
Use provided context if available.

Context:
{context}

Return strict JSON array where each item has:
- id (int)
- type
- question
- options (array, for mcq only)
- answer
- explanation
""".strip()

    quiz_items: list[dict[str, Any]]
    try:
        raw = _llm_generate(prompt)
        parsed = json.loads(_extract_json_block(raw))
        if isinstance(parsed, dict):
            parsed = parsed.get("questions", [])
        if not isinstance(parsed, list):
            parsed = []
        quiz_items = [x for x in parsed if isinstance(x, dict)]
    except Exception:
        quiz_items = []

    if not quiz_items:
        quiz_items = _fallback_quiz(req.topic, req.quiz_type, req.num_questions)

    quiz_items = _dedup_questions(quiz_items, req.num_questions)
    if len(quiz_items) < req.num_questions:
        quiz_items.extend(_fallback_quiz(req.topic, req.quiz_type, req.num_questions - len(quiz_items)))
        quiz_items = _dedup_questions(quiz_items, req.num_questions)

    performance = state["performance"].setdefault(req.user_id, {})
    generated = performance.setdefault("generated_quizzes", [])
    generated.append({
        "at": _now_iso(),
        "topic": req.topic,
        "quiz_type": req.quiz_type,
        "questions": quiz_items,
    })
    if len(generated) > 100:
        del generated[:-100]

    _save_state(state)
    return {
        "status": "ok",
        "topic": req.topic,
        "quiz_type": req.quiz_type,
        "questions": quiz_items,
        "grounded": bool(docs),
    }


@app.post("/quiz/evaluate")
def evaluate_quiz(req: QuizEvaluateRequest, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    auth_user = _auth_user_id(state, authorization)
    if req.user_id != auth_user:
        raise HTTPException(status_code=403, detail="Cannot evaluate quiz for another user")
    _ensure_user_exists(state, req.user_id)

    if not req.quiz:
        raise HTTPException(status_code=400, detail="Quiz payload is empty")
    if len(req.answers) != len(req.quiz):
        raise HTTPException(status_code=400, detail="Answers count must match number of questions")

    details: list[dict[str, Any]] = []
    correct = 0

    for idx, (item, user_answer) in enumerate(zip(req.quiz, req.answers), start=1):
        expected = str(item.get("answer", "")).strip().lower()
        actual = str(user_answer).strip().lower()
        ok = bool(expected) and actual == expected
        if ok:
            correct += 1
        details.append(
            {
                "index": idx,
                "question": item.get("question", ""),
                "expected": item.get("answer", ""),
                "actual": user_answer,
                "correct": ok,
            }
        )

    score_ratio = correct / max(1, len(req.quiz))
    feedback_req = FeedbackRequest(
        user_id=req.user_id,
        topic=req.topic,
        score=float(correct),
        out_of=float(len(req.quiz)),
        skipped_topics=[],
        repeated_questions=[],
    )
    # Reuse adaptive loop so mastery/recommendations evolve immediately.
    submit_feedback(feedback_req, authorization=authorization)

    return {
        "status": "ok",
        "topic": req.topic,
        "correct": correct,
        "total": len(req.quiz),
        "score_ratio": round(score_ratio, 3),
        "details": details,
    }


@app.get("/learning-path/{user_id}")
def learning_path(user_id: str, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    _assert_user_scope(state, authorization, user_id)
    _ensure_user_exists(state, user_id)
    modules = _aggregate_modules(state["docs"].get(user_id, []))
    profile = state["profiles"][user_id]
    mastery = profile.get("mastery_by_topic", {})

    enriched = []
    for mod in modules:
        key = f"{mod['source']}::{mod['topic']}"
        enriched.append({
            **mod,
            "mastery": float(mastery.get(key, 0.0)),
        })

    return {
        "user_id": user_id,
        "modules": enriched,
        "profile": {
            "goals": profile.get("goals", ""),
            "pace": profile.get("pace", "balanced"),
            "learning_style": profile.get("preferred_learning_style", "mixed"),
        },
    }


@app.post("/study-plan")
def create_study_plan(req: PlanRequest, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    auth_user = _auth_user_id(state, authorization)
    if req.user_id != auth_user:
        raise HTTPException(status_code=403, detail="Cannot create plan for another user")
    _ensure_user_exists(state, req.user_id)

    modules = _aggregate_modules(state["docs"].get(req.user_id, []))
    plan = _build_study_plan(modules, req.goal, req.days, req.hours_per_day, req.cadence)
    feasibility_note = "Plan generated from your uploaded modules."
    if not modules:
        feasibility_note = "No documents uploaded yet. Generated a placeholder plan; upload content for adaptive planning."
    elif req.days <= 3 and len(modules) > 12:
        feasibility_note = "Goal is aggressive for available modules; prioritize high-yield topics and revision blocks."

    state["study_plans"][req.user_id] = {
        "created_at": _now_iso(),
        "goal": req.goal,
        "days": req.days,
        "hours_per_day": req.hours_per_day,
        "cadence": req.cadence,
        "feasibility_note": feasibility_note,
        "plan": plan,
    }

    state["profiles"][req.user_id]["goals"] = req.goal
    _save_state(state)
    return {
        "status": "ok",
        "user_id": req.user_id,
        "feasibility_note": feasibility_note,
        "plan": state["study_plans"][req.user_id],
    }


@app.get("/study-plan/{user_id}")
def get_study_plan(user_id: str, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    _assert_user_scope(state, authorization, user_id)
    _ensure_user_exists(state, user_id)
    return {
        "status": "ok",
        "plan": state["study_plans"].get(user_id, {}),
    }


@app.post("/feedback")
def submit_feedback(req: FeedbackRequest, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    auth_user = _auth_user_id(state, authorization)
    if req.user_id != auth_user:
        raise HTTPException(status_code=403, detail="Cannot submit feedback for another user")
    _ensure_user_exists(state, req.user_id)

    performance = state["performance"][req.user_id]
    profile = state["profiles"][req.user_id]

    score_ratio = max(0.0, min(1.0, req.score / req.out_of))
    performance["quiz_history"].append(
        {
            "at": _now_iso(),
            "topic": req.topic,
            "score": req.score,
            "out_of": req.out_of,
            "score_ratio": score_ratio,
        }
    )
    if len(performance["quiz_history"]) > 400:
        del performance["quiz_history"][:-400]

    performance["skipped_topics"].extend(req.skipped_topics)
    performance["repeated_questions"].extend(req.repeated_questions)
    performance["skipped_topics"] = performance["skipped_topics"][-200:]
    performance["repeated_questions"] = performance["repeated_questions"][-300:]

    weak_concepts = profile.get("weak_concepts", {})
    item = weak_concepts.get(
        req.topic,
        {
            "mastery": 0.5,
            "interval_days": 1,
            "next_review": _today_date(),
            "last_score": 0.0,
        },
    )

    if score_ratio >= 0.8:
        item["mastery"] = min(1.0, float(item.get("mastery", 0.5)) + 0.12)
        item["interval_days"] = int(max(1, round(float(item.get("interval_days", 1)) * 1.8)))
    elif score_ratio >= 0.5:
        item["mastery"] = min(1.0, float(item.get("mastery", 0.5)) + 0.03)
        item["interval_days"] = int(max(1, round(float(item.get("interval_days", 1)) * 1.2)))
    else:
        item["mastery"] = max(0.0, float(item.get("mastery", 0.5)) - 0.18)
        item["interval_days"] = 1

    item["last_score"] = score_ratio
    item["next_review"] = (datetime.now(timezone.utc) + timedelta(days=int(item["interval_days"]))).date().isoformat()
    weak_concepts[req.topic] = item
    profile["weak_concepts"] = weak_concepts

    key = req.topic
    mastery_map = profile.get("mastery_by_topic", {})
    mastery_map[key] = round(score_ratio, 3)
    profile["mastery_by_topic"] = mastery_map

    if score_ratio >= 0.8 and req.topic not in profile.get("known_concepts", []):
        profile.setdefault("known_concepts", []).append(req.topic)

    if score_ratio < 0.5 and req.topic not in profile.get("weaknesses", []):
        profile.setdefault("weaknesses", []).append(req.topic)

    profile["xp"] = int(profile.get("xp", 0)) + int(20 * score_ratio)

    _rebalance_plan_for_weak_topics(state, req.user_id)
    _save_state(state)
    return {
        "status": "ok",
        "score_ratio": score_ratio,
        "updated_topic": req.topic,
        "spaced_repetition": weak_concepts[req.topic],
        "mastery": profile["mastery_by_topic"].get(req.topic, 0),
    }


@app.get("/recommendations/{user_id}")
def recommendations(user_id: str, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    _assert_user_scope(state, authorization, user_id)
    _ensure_user_exists(state, user_id)

    profile = state["profiles"][user_id]
    sessions = state["sessions"].get(user_id, [])
    docs = state["docs"].get(user_id, [])

    weak = profile.get("weak_concepts", {})
    today = datetime.now(timezone.utc).date()
    due = []
    for topic, info in weak.items():
        next_review = info.get("next_review", _today_date())
        due_date = datetime.fromisoformat(next_review).date()
        if due_date <= today:
            due.append({"topic": topic, **info})

    recent_intent = sessions[-1]["intent"] if sessions else "qa"
    modules = _aggregate_modules(docs)

    next_topics = []
    for mod in modules[:8]:
        topic = mod.get("topic", "")
        if topic in weak:
            continue
        next_topics.append(topic)
    next_topics = list(dict.fromkeys(next_topics))[:3]

    quick_questions = [
        f"In one sentence, what is the key idea of {t}?" for t in next_topics[:2]
    ]

    overload_signal = len(sessions) >= 3 and all((s.get("intent") == "deep_explanation") for s in sessions[-3:])
    nudge = "You are doing great. Keep the momentum."
    if overload_signal:
        nudge = "You may be overloaded. Switch to 2-minute revision mode for one cycle."
    elif due:
        nudge = f"Time to revisit weak area: {due[0]['topic']} with spaced repetition."

    return {
        "user_id": user_id,
        "mentor_nudge": nudge,
        "recent_intent": recent_intent,
        "review_due": due[:5],
        "suggest_next_topics": next_topics,
        "reinforcement_questions": quick_questions,
        "consistency": {
            "study_streak": int(profile.get("study_streak", 0)),
            "xp": int(profile.get("xp", 0)),
        },
    }


@app.get("/dashboard/{user_id}")
def dashboard(user_id: str, authorization: Annotated[str | None, Header()] = None):
    state = _load_state()
    _assert_user_scope(state, authorization, user_id)
    _ensure_user_exists(state, user_id)

    profile = state["profiles"][user_id]
    performance = state["performance"][user_id]
    docs = state["docs"][user_id]
    sessions = state["sessions"][user_id]

    last_quiz = performance.get("quiz_history", [])[-5:]
    avg_score = 0.0
    if last_quiz:
        avg_score = sum(x.get("score_ratio", 0.0) for x in last_quiz) / len(last_quiz)

    return {
        "user": state["users"][user_id],
        "profile": profile,
        "metrics": {
            "documents_uploaded": len(docs),
            "sessions": len(sessions),
            "avg_recent_quiz_score": round(avg_score, 3),
            "mastered_topics": len([x for x in profile.get("mastery_by_topic", {}).values() if x >= 0.8]),
            "weak_topics": len(profile.get("weak_concepts", {})),
        },
        "recent_sessions": sessions[-10:],
    }


@app.post("/ingest")
def trigger_ingest():
    """Legacy endpoint to run ingest scripts."""
    ingest_path = BASE_DIR / "scripts" / "ingest.py"
    embed_path = BASE_DIR / "scripts" / "embed_index.py"

    subprocess.run([sys.executable, str(ingest_path)], check=False)
    subprocess.run([sys.executable, str(embed_path)], check=False)
    return {"status": "ingest_started"}


@app.get("/status")
def get_status():
    state = _load_state()
    total_users = len(state.get("users", {}))
    total_docs = sum(len(v) for v in state.get("docs", {}).values())
    return {
        "platform": "MentorFlow",
        "users": total_users,
        "uploaded_documents": total_docs,
        "model": GENAI_MODEL,
    }