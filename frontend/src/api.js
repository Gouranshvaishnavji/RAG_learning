import axios from "axios";

const api = axios.create({
  baseURL: "http://127.0.0.1:8000",
  headers: {
    "Content-Type": "application/json",
  },
});

export const getStatus = () => api.get("/status");

export const ingestDocuments = () => api.post("/ingest");

export const askQuestion = (question, top_k = 3) =>
  api.post("/query", {
    question,
    top_k,
  });

export default api;