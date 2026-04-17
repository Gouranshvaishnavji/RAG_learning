const API_BASE = "http://127.0.0.1:8000";

function getAuthToken() {
  return localStorage.getItem("mentorflow_token") || "";
}

export function setAuthToken(token) {
  if (token) localStorage.setItem("mentorflow_token", token);
}

export function clearAuthToken() {
  localStorage.removeItem("mentorflow_token");
}

function authHeaders(extra = {}) {
  const token = getAuthToken();
  return token
    ? { ...extra, Authorization: `Bearer ${token}` }
    : { ...extra };
}

async function readError(res) {
  const text = await res.text().catch(() => "");
  return text || `Server responded with ${res.status}`;
}

async function jsonFetch(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) throw new Error(await readError(res));
  return await res.json();
}

export async function signup(payload) {
  return await jsonFetch(`${API_BASE}/auth/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function login(payload) {
  return await jsonFetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getProfile(userId) {
  return await jsonFetch(`${API_BASE}/profile/${encodeURIComponent(userId)}`, {
    headers: authHeaders(),
  });
}

export async function updateProfile(userId, payload) {
  return await jsonFetch(`${API_BASE}/profile/${encodeURIComponent(userId)}`, {
    method: "PUT",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
}

export async function uploadDocuments(userId, files) {
  if (!files || files.length === 0) throw new Error("No files selected");

  const form = new FormData();
  form.append("user_id", userId);
  for (const file of files) form.append("files", file);

  return await jsonFetch(`${API_BASE}/upload`, {
    method: "POST",
    headers: authHeaders(),
    body: form,
  });
}

export async function studyQuery(payload) {
  return await jsonFetch(`${API_BASE}/query`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
}

export async function getLearningPath(userId) {
  return await jsonFetch(`${API_BASE}/learning-path/${encodeURIComponent(userId)}`, {
    headers: authHeaders(),
  });
}

export async function createStudyPlan(payload) {
  return await jsonFetch(`${API_BASE}/study-plan`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
}

export async function getStudyPlan(userId) {
  return await jsonFetch(`${API_BASE}/study-plan/${encodeURIComponent(userId)}`, {
    headers: authHeaders(),
  });
}

export async function submitFeedback(payload) {
  return await jsonFetch(`${API_BASE}/feedback`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
}

export async function getRecommendations(userId) {
  return await jsonFetch(`${API_BASE}/recommendations/${encodeURIComponent(userId)}`, {
    headers: authHeaders(),
  });
}

export async function getDashboard(userId) {
  return await jsonFetch(`${API_BASE}/dashboard/${encodeURIComponent(userId)}`, {
    headers: authHeaders(),
  });
}

export async function generateQuiz(payload) {
  return await jsonFetch(`${API_BASE}/quiz/generate`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
}

export async function evaluateQuiz(payload) {
  return await jsonFetch(`${API_BASE}/quiz/evaluate`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
}
