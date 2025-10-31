// frontend/src/api.js
export async function askQuestion(question) {
  try {
    const res = await fetch("http://127.0.0.1:8000/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, top_k: 3 }),
    });
    if (!res.ok) throw new Error(`Server responded with ${res.status}`);
    return await res.json();
  } catch (err) {
    // Surface network errors clearly to the UI
    throw new Error(`Failed to contact API: ${err.message}`);
  }
}