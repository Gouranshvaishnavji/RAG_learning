from __future__ import annotations

import io
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

import requests
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

BASE_URL = "http://127.0.0.1:8000"


@dataclass
class TestResult:
    suite: str
    name: str
    passed: bool
    details: str


results: list[TestResult] = []
failures: list[dict[str, Any]] = []


def record(suite: str, name: str, condition: bool, details: str, *, inp: Any = None, expected: Any = None, actual: Any = None, root_cause: str = "") -> None:
    results.append(TestResult(suite=suite, name=name, passed=condition, details=details))
    if not condition:
        failures.append(
            {
                "suite": suite,
                "test": name,
                "input": inp,
                "expected": expected,
                "actual": actual,
                "root_cause": root_cause or details,
            }
        )


def mk_pdf_bytes(text: str, repeat: int = 1) -> bytes:
    buff = io.BytesIO()
    c = canvas.Canvas(buff, pagesize=letter)
    y = 760
    for _ in range(repeat):
        for line in text.split("\n"):
            c.drawString(72, y, line[:95])
            y -= 16
            if y < 72:
                c.showPage()
                y = 760
    c.save()
    return buff.getvalue()


def post_json(path: str, payload: dict[str, Any], token: str | None = None, timeout: int = 120) -> requests.Response:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.post(f"{BASE_URL}{path}", headers=headers, json=payload, timeout=timeout)


def get_req(path: str, token: str | None = None, timeout: int = 120) -> requests.Response:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.get(f"{BASE_URL}{path}", headers=headers, timeout=timeout)


def post_upload(user_id: str, files: list[tuple[str, bytes, str]], token: str) -> requests.Response:
    req_files = [("files", (name, content, mime)) for name, content, mime in files]
    headers = {"Authorization": f"Bearer {token}"}
    return requests.post(f"{BASE_URL}/upload", data={"user_id": user_id}, files=req_files, headers=headers, timeout=300)


def run() -> None:
    ts = int(time.time())
    email1 = f"qa_user_{ts}@example.com"
    email2 = f"qa_user2_{ts}@example.com"
    password = "SecurePass123"

    # ---------- Suite 1: Auth ----------
    suite = "AUTH + USER MANAGEMENT"
    signup_payload = {
        "name": "QA User",
        "email": email1,
        "password": password,
        "goals": "Finish OS in 7 days",
        "preferred_learning_style": "visual",
        "pace": "balanced",
    }
    r = post_json("/auth/signup", signup_payload)
    record(suite, "Signup valid", r.status_code == 200, f"status={r.status_code}", inp=signup_payload, expected=200, actual=r.status_code)
    data_signup = r.json() if r.ok else {}
    token1 = data_signup.get("token", "")
    user1 = data_signup.get("user", {})

    r_dup = post_json("/auth/signup", signup_payload)
    record(suite, "Signup duplicate email", r_dup.status_code == 409, f"status={r_dup.status_code}", inp=signup_payload, expected=409, actual=r_dup.status_code)

    r_login_ok = post_json("/auth/login", {"email": email1, "password": password})
    token_login = r_login_ok.json().get("token", "") if r_login_ok.ok else ""
    record(suite, "Login correct credentials", r_login_ok.status_code == 200 and bool(token_login), f"status={r_login_ok.status_code}", inp={"email": email1}, expected="200 + token", actual=r_login_ok.text[:200])

    r_login_bad = post_json("/auth/login", {"email": email1, "password": "wrong-pass"})
    record(suite, "Login wrong password rejection", r_login_bad.status_code == 401, f"status={r_login_bad.status_code}", inp={"email": email1}, expected=401, actual=r_login_bad.status_code)

    r_profile_auth = get_req(f"/profile/{user1.get('id')}", token_login)
    record(suite, "Session persistence across requests", r_profile_auth.status_code == 200, f"status={r_profile_auth.status_code}", inp="GET profile with login token", expected=200, actual=r_profile_auth.status_code)

    r_profile_unauth = get_req(f"/profile/{user1.get('id')}")
    record(suite, "Unauthorized blocked on protected route", r_profile_unauth.status_code == 401, f"status={r_profile_unauth.status_code}", inp="GET profile without token", expected=401, actual=r_profile_unauth.status_code)

    r_empty_fields = post_json("/auth/signup", {"name": "", "email": "", "password": ""})
    record(suite, "Empty field validation", r_empty_fields.status_code in {422, 400}, f"status={r_empty_fields.status_code}", inp={"name": "", "email": "", "password": ""}, expected="422/400", actual=r_empty_fields.status_code)

    r_bad_email = post_json("/auth/signup", {"name": "A", "email": "not-an-email", "password": "abcdef", "goals": "x", "preferred_learning_style": "mixed", "pace": "balanced"})
    record(suite, "Invalid email format rejected", r_bad_email.status_code in {422, 400}, f"status={r_bad_email.status_code}", inp={"email": "not-an-email"}, expected="422/400", actual=r_bad_email.status_code)

    r_long = post_json("/auth/signup", {
        "name": "A" * 200,
        "email": f"long_{ts}@example.com",
        "password": "p" * 6,
        "goals": "g" * 10,
        "preferred_learning_style": "mixed",
        "pace": "balanced",
    })
    record(suite, "Very long input rejected", r_long.status_code in {422, 400}, f"status={r_long.status_code}", inp="name length=200", expected="422/400", actual=r_long.status_code)

    # ---------- Suite 2: Upload ----------
    suite = "DOCUMENT UPLOAD + PROCESSING"
    user1_id = user1.get("id")
    os_text = (
        "Chapter 1 Operating Systems\n"
        "OS scheduling chooses which process runs next. Round Robin, FCFS, and Priority scheduling are key algorithms.\n"
        "A scheduler balances throughput, waiting time, and response time.\n"
        "Chapter 2 Memory Management\n"
        "Paging divides memory into fixed-size pages and uses page tables for mapping.\n"
    )
    pdf_good = mk_pdf_bytes(os_text, repeat=2)
    r_upload_pdf = post_upload(user1_id, [("os_notes.pdf", pdf_good, "application/pdf")], token_login)
    upload_pdf_json = r_upload_pdf.json() if r_upload_pdf.ok else {}
    record(suite, "Valid PDF upload parsed/chunked", r_upload_pdf.status_code == 200 and upload_pdf_json.get("total_chunks_added", 0) > 0, f"status={r_upload_pdf.status_code}", inp="os_notes.pdf", expected="200 and chunks>0", actual=upload_pdf_json)

    r_upload_dup = post_upload(user1_id, [("os_notes.pdf", pdf_good, "application/pdf")], token_login)
    dup_json = r_upload_dup.json() if r_upload_dup.ok else {}
    record(suite, "Duplicate upload deduplicated", r_upload_dup.status_code == 200 and dup_json.get("duplicates_skipped", 0) >= 1, f"status={r_upload_dup.status_code}", inp="same pdf twice", expected="duplicates_skipped>=1", actual=dup_json)

    corrupt_pdf = b"%PDF-1.4\nTHIS_IS_NOT_A_VALID_PDF_OBJECT_STREAM"
    r_corrupt = post_upload(user1_id, [("corrupt.pdf", corrupt_pdf, "application/pdf")], token_login)
    ok_corrupt = (r_corrupt.status_code == 400) or (r_corrupt.status_code == 200 and (r_corrupt.json().get("failed_files") or []))
    record(suite, "Corrupted PDF graceful failure", ok_corrupt, f"status={r_corrupt.status_code}", inp="corrupt.pdf", expected="400 or failed_files", actual=r_corrupt.text[:250])

    empty_pdf = b""
    r_empty_pdf = post_upload(user1_id, [("empty.pdf", empty_pdf, "application/pdf")], token_login)
    ok_empty_pdf = (r_empty_pdf.status_code == 400) or (r_empty_pdf.status_code == 200 and (r_empty_pdf.json().get("failed_files") or []))
    record(suite, "Empty PDF graceful failure", ok_empty_pdf, f"status={r_empty_pdf.status_code}", inp="empty.pdf", expected="400 or failed_files", actual=r_empty_pdf.text[:250])

    large_pdf_like = b"0" * (21 * 1024 * 1024)
    r_large = post_upload(user1_id, [("large.pdf", large_pdf_like, "application/pdf")], token_login)
    ok_large = (r_large.status_code == 400) or (r_large.status_code == 200 and (r_large.json().get("failed_files") or []))
    record(suite, "Large PDF stress graceful handling", ok_large, f"status={r_large.status_code}", inp="large.pdf(21MB)", expected="graceful failure", actual=r_large.text[:250])

    # ---------- Suite 3: Intent ----------
    suite = "INTENT ENGINE VALIDATION"
    intent_cases = [
        ("summarize chapter 1", "summarization"),
        ("explain OS scheduling simply", "deep_explanation"),
        ("test me on DBMS normalization", "testing"),
        ("revise key formulas quickly", "revision"),
        ("explain this", "deep_explanation"),
    ]
    for q, expected_intent in intent_cases:
        r_q = post_json("/query", {"user_id": user1_id, "question": q, "top_k": 5, "mode": "auto"}, token_login, timeout=240)
        body = r_q.json() if r_q.ok else {}
        got = body.get("intent", {}).get("intent")
        record(suite, f"Intent for '{q}'", r_q.status_code == 200 and got == expected_intent, f"status={r_q.status_code} intent={got}", inp=q, expected=expected_intent, actual=got)

    r_diff = post_json("/query", {"user_id": user1_id, "question": "explain OS scheduling simply", "top_k": 5}, token_login, timeout=240)
    diff = r_diff.json().get("intent", {}).get("difficulty_signal") if r_diff.ok else None
    record(suite, "Difficulty signal simple/easy", diff == "easy", f"difficulty={diff}", inp="explain ... simply", expected="easy", actual=diff)

    r_multi = post_json("/query", {"user_id": user1_id, "question": "summarize and test me on chapter 1", "top_k": 5}, token_login, timeout=240)
    sec = r_multi.json().get("intent", {}).get("secondary_intents", []) if r_multi.ok else []
    record(suite, "Multi-intent captures secondary intents", r_multi.status_code == 200 and len(sec) >= 1, f"secondary={sec}", inp="summarize and test me", expected="secondary intents present", actual=sec)

    # ---------- Suite 4 + 5: Mentor quality + RAG ----------
    suite = "AI RESPONSE QUALITY + RAG"
    r_rel = post_json("/query", {"user_id": user1_id, "question": "Explain Round Robin scheduling from chapter 1", "top_k": 6}, token_login, timeout=240)
    rel_body = r_rel.json() if r_rel.ok else {}
    rel_answer = rel_body.get("answer", "")
    has_layers = all(k in rel_answer for k in ["Analogy Layer:", "Technical Explanation:", "Real-world Use Case:"])
    record(suite, "Layered mentor response format", r_rel.status_code == 200 and has_layers, f"status={r_rel.status_code}", inp="Explain Round Robin scheduling", expected="3 layers", actual=rel_answer[:220])

    grounded = bool(rel_body.get("grounded"))
    top_source = (rel_body.get("retrieved") or [{}])[0].get("meta", {}).get("source")
    record(suite, "Grounded answer for related question", grounded and top_source == "os_notes.pdf", f"grounded={grounded}, source={top_source}", inp="Round Robin", expected="grounded true + os_notes.pdf", actual={"grounded": grounded, "source": top_source})

    r_unrel = post_json("/query", {"user_id": user1_id, "question": "Who won the football world cup in 1998?", "top_k": 6}, token_login, timeout=240)
    unrel_body = r_unrel.json() if r_unrel.ok else {}
    record(suite, "Unrelated question avoids fabrication from PDF", r_unrel.status_code == 200 and not bool(unrel_body.get("grounded")), f"grounded={unrel_body.get('grounded')}", inp="football question", expected="grounded false", actual=unrel_body.get("grounded"))

    # Context leakage test with second user
    r2_signup = post_json("/auth/signup", {
        "name": "QA User Two",
        "email": email2,
        "password": password,
        "goals": "Study DBMS",
        "preferred_learning_style": "mixed",
        "pace": "balanced",
    })
    d2 = r2_signup.json() if r2_signup.ok else {}
    token2 = d2.get("token", "")
    user2_id = d2.get("user", {}).get("id", "")

    dbms_txt = b"Chapter 1 DBMS normalization ensures reduced redundancy and anomaly control."
    r2_upload = post_upload(user2_id, [("dbms.txt", dbms_txt, "text/plain")], token2)
    record(suite, "Second user upload success", r2_upload.status_code == 200, f"status={r2_upload.status_code}", inp="dbms.txt", expected=200, actual=r2_upload.status_code)

    r_leak = post_json("/query", {"user_id": user1_id, "question": "What is normalization?", "top_k": 5}, token_login, timeout=240)
    leak_sources = [x.get("meta", {}).get("source") for x in (r_leak.json().get("retrieved") or [])] if r_leak.ok else []
    record(suite, "No context leakage across users", "dbms.txt" not in leak_sources, f"sources={leak_sources}", inp="user1 query normalization", expected="no dbms.txt", actual=leak_sources)

    # ---------- Suite 6: Quiz ----------
    suite = "QUIZ GENERATION + EVALUATION"
    r_quiz = post_json("/quiz/generate", {
        "user_id": user1_id,
        "topic": "OS scheduling",
        "quiz_type": "mcq",
        "difficulty": "medium",
        "num_questions": 5,
    }, token_login, timeout=240)
    q_body = r_quiz.json() if r_quiz.ok else {}
    questions = q_body.get("questions", [])
    uniq_q = len(set((q.get("question", "") for q in questions)))
    relevant = any("scheduling" in q.get("question", "").lower() for q in questions)
    record(suite, "Quiz generated with relevance", r_quiz.status_code == 200 and len(questions) == 5 and relevant, f"status={r_quiz.status_code}", inp="generate quiz scheduling", expected="5 relevant questions", actual=questions)
    record(suite, "No repeated quiz questions", uniq_q == len(questions), f"unique={uniq_q}/{len(questions)}", inp="generated quiz", expected="all unique", actual=questions)

    answers = [str(q.get("answer", "")) for q in questions]
    r_eval = post_json("/quiz/evaluate", {
        "user_id": user1_id,
        "topic": "OS scheduling",
        "quiz": questions,
        "answers": answers,
    }, token_login, timeout=240)
    eval_body = r_eval.json() if r_eval.ok else {}
    record(suite, "Quiz evaluation correctness", r_eval.status_code == 200 and eval_body.get("score_ratio", 0) >= 0.8, f"status={r_eval.status_code}", inp="answers=answer_key", expected="high score", actual=eval_body)

    r_eval_bad = post_json("/quiz/evaluate", {
        "user_id": user1_id,
        "topic": "OS scheduling",
        "quiz": questions,
        "answers": ["A"],
    }, token_login, timeout=240)
    record(suite, "Invalid answer format rejected", r_eval_bad.status_code == 400, f"status={r_eval_bad.status_code}", inp="answers length mismatch", expected=400, actual=r_eval_bad.status_code)

    r_quiz_empty = post_json("/quiz/generate", {
        "user_id": user1_id,
        "topic": "",
        "quiz_type": "mcq",
        "difficulty": "medium",
        "num_questions": 3,
    }, token_login)
    record(suite, "Empty quiz topic rejected", r_quiz_empty.status_code in {422, 400}, f"status={r_quiz_empty.status_code}", inp="empty topic", expected="400/422", actual=r_quiz_empty.status_code)

    # ---------- Suite 7 + 8 + 12 + 13: Adaptive loop ----------
    suite = "ADAPTIVE LOOP + PLAN + RECOMMENDATIONS + MASTERY"
    r_fb1 = post_json("/feedback", {
        "user_id": user1_id,
        "topic": "OS scheduling",
        "score": 2,
        "out_of": 10,
        "skipped_topics": ["interrupts"],
        "repeated_questions": ["what is round robin"],
    }, token_login)
    fb1 = r_fb1.json() if r_fb1.ok else {}
    weak_ok = r_fb1.status_code == 200 and fb1.get("spaced_repetition", {}).get("interval_days") == 1
    record(suite, "Weak topic identified after low score", weak_ok, f"status={r_fb1.status_code}", inp="score 2/10", expected="interval=1 weak concept", actual=fb1)

    r_plan = post_json("/study-plan", {
        "user_id": user1_id,
        "goal": "Finish OS in 7 days",
        "days": 7,
        "hours_per_day": 2,
        "cadence": "daily",
    }, token_login)
    plan_body = r_plan.json() if r_plan.ok else {}
    day_count = len(((plan_body.get("plan") or {}).get("plan") or []))
    record(suite, "Study plan generated with daily breakdown", r_plan.status_code == 200 and day_count == 7, f"status={r_plan.status_code}", inp="Finish OS in 7 days", expected="7-day plan", actual=day_count)

    r_plan_unreal = post_json("/study-plan", {
        "user_id": user1_id,
        "goal": "Finish everything in 1 day",
        "days": 1,
        "hours_per_day": 0.5,
        "cadence": "daily",
    }, token_login)
    note = r_plan_unreal.json().get("feasibility_note", "") if r_plan_unreal.ok else ""
    record(suite, "Unrealistic plan returns feasibility note", r_plan_unreal.status_code == 200 and bool(note), f"status={r_plan_unreal.status_code}", inp="1-day goal", expected="feasibility note", actual=note)

    r_plan_missing = post_json("/study-plan", {
        "user_id": user2_id,
        "goal": "Start DBMS in 5 days",
        "days": 5,
        "hours_per_day": 1,
        "cadence": "daily",
    }, token2)
    note2 = r_plan_missing.json().get("feasibility_note", "") if r_plan_missing.ok else ""
    record(suite, "Missing content plan warning", r_plan_missing.status_code == 200 and bool(note2), f"status={r_plan_missing.status_code}", inp="new user low content", expected="note present", actual=note2)

    r_rec_before = get_req(f"/recommendations/{user1_id}", token_login)
    rec_before = r_rec_before.json() if r_rec_before.ok else {}

    r_fb2 = post_json("/feedback", {
        "user_id": user1_id,
        "topic": "OS scheduling",
        "score": 9,
        "out_of": 10,
        "skipped_topics": [],
        "repeated_questions": [],
    }, token_login)

    r_rec_after = get_req(f"/recommendations/{user1_id}", token_login)
    rec_after = r_rec_after.json() if r_rec_after.ok else {}
    changed = json.dumps(rec_before, sort_keys=True) != json.dumps(rec_after, sort_keys=True)
    record(suite, "Recommendations adapt after performance updates", r_rec_before.status_code == 200 and r_rec_after.status_code == 200 and changed, f"changed={changed}", inp="before/after feedback", expected="different recommendations", actual={"before": rec_before, "after": rec_after})

    r_dash = get_req(f"/dashboard/{user1_id}", token_login)
    dash = r_dash.json() if r_dash.ok else {}
    has_mastery = (dash.get("profile", {}).get("mastery_by_topic") or {}).get("OS scheduling") is not None
    record(suite, "Mastery tracking updates dashboard", r_dash.status_code == 200 and has_mastery, f"status={r_dash.status_code}", inp="dashboard after feedback", expected="mastery topic exists", actual=dash.get("profile", {}).get("mastery_by_topic"))

    # ---------- Suite 9: Contextual memory ----------
    suite = "CONTEXTUAL MEMORY"
    r_q1 = post_json("/query", {"user_id": user1_id, "question": "Explain paging in memory management", "top_k": 5}, token_login, timeout=240)
    r_q2 = post_json("/query", {"user_id": user1_id, "question": "Now give me a quicker revision of what I struggled with", "top_k": 5, "mode": "revision"}, token_login, timeout=240)
    rec = get_req(f"/recommendations/{user1_id}", token_login)
    recj = rec.json() if rec.ok else {}
    continuity = r_q1.status_code == 200 and r_q2.status_code == 200 and bool(recj.get("recent_intent"))
    record(suite, "Continuity across sessions retained", continuity, f"status={r_q1.status_code}/{r_q2.status_code}", inp="follow-up query", expected="session continuity signals", actual=recj)

    # ---------- Suite 14: Performance/stability ----------
    suite = "PERFORMANCE + STABILITY"
    def qcall(i: int) -> tuple[int, float]:
        start = time.perf_counter()
        r = post_json(
            "/query",
            {"user_id": user1_id, "question": f"Explain scheduling concept variant {i}", "top_k": 3},
            token_login,
            timeout=240,
        )
        elapsed = time.perf_counter() - start
        return r.status_code, elapsed

    futures = []
    latencies: list[float] = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for i in range(12):
            futures.append(ex.submit(qcall, i))
        for f in as_completed(futures):
            code, t = f.result()
            latencies.append(t)
            if code != 200:
                failures.append({
                    "suite": suite,
                    "test": "Concurrent query request",
                    "input": "parallel query",
                    "expected": 200,
                    "actual": code,
                    "root_cause": "Non-200 during concurrency",
                })

    p95 = sorted(latencies)[int(0.95 * (len(latencies) - 1))] if latencies else 999
    no_crash = len([x for x in failures if x.get("suite") == suite]) == 0
    record(suite, "Concurrent requests remain stable", no_crash, f"p95={p95:.2f}s", inp="12 parallel /query", expected="no non-200", actual=f"p95={p95:.2f}s")

    # ---------- Suite 15: Build/type safety ----------
    suite = "TYPE SAFETY + BUILD VALIDATION"
    # Backend/Frontend builds are run externally in shell and treated as pass here if API is responsive and endpoints work.
    openapi = get_req("/openapi.json")
    record(suite, "API schema available", openapi.status_code == 200, f"status={openapi.status_code}", inp="GET /openapi.json", expected=200, actual=openapi.status_code)

    summary = {
        "total": len(results),
        "passed": len([r for r in results if r.passed]),
        "failed": len([r for r in results if not r.passed]),
        "results": [r.__dict__ for r in results],
        "failures": failures,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    run()
