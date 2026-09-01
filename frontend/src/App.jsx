import React, { useEffect, useState } from "react";
import {
  askQuestion,
  getStatus,
  ingestDocuments,
} from "./api";

const suggestions = [
  "What is Aspirin used for?",
  "What are the side effects of Aspirin?",
  "Who should avoid taking Aspirin?",
  "What is the recommended dosage?",
  "Can Aspirin interact with other medicines?",
  "Summarize the uploaded documents.",
  "Explain this document like I'm a beginner.",
  "List the important warnings.",
];

function App() {
  const [status, setStatus] = useState(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [retrieved, setRetrieved] = useState([]);
  const [loading, setLoading] = useState(false);
  const [history, setHistory] = useState([]);

  useEffect(() => {
    loadStatus();
  }, []);

  async function loadStatus() {
    try {
      const res = await getStatus();
      setStatus(res.data);
    } catch {
      setStatus(null);
    }
  }

  async function handleAsk() {
    if (!question.trim()) return;

    setLoading(true);

    try {
      const res = await askQuestion(question);

      setAnswer(res.data.answer);
      setRetrieved(res.data.retrieved);

      setHistory((prev) => [
        {
          question,
          answer: res.data.answer,
        },
        ...prev,
      ]);
    } catch (err) {
      alert("Couldn't reach the backend.", err);
    }

    setLoading(false);
  }

  async function handleIngest() {
    try {
      setLoading(true);

      await ingestDocuments();

      alert(
        "Documents are being processed. Refresh the status in a few moments."
      );

      loadStatus();
    } catch {
      alert("Document ingestion failed.");
    }

    setLoading(false);
  }

  return (
    <div
      style={{
        maxWidth: 1100,
        margin: "40px auto",
        fontFamily: "Arial",
        lineHeight: 1.6,
      }}
    >
      <h1>PharmaDoc RAG Assistant</h1>

      <p>
        Ask questions about your uploaded pharmaceutical
        documents. The assistant first searches your document
        collection, retrieves the most relevant sections, and
        then uses Gemini to generate an answer grounded in those
        results.
      </p>

      <hr />

      <h2>Backend Status</h2>

      {status ? (
        <>
          <p>
            <strong>Collection:</strong>{" "}
            {status.collection}
          </p>

          <p>
            <strong>Indexed Chunks:</strong>{" "}
            {status.document_count}
          </p>
        </>
      ) : (
        <p>Backend is not reachable.</p>
      )}

      <button onClick={loadStatus} type="button">
        Refresh Status
      </button>

      <button
        onClick={handleIngest}
        style={{ marginLeft: 10 }}
        type="button"
      >
        Ingest Documents
      </button>

      <hr />

      <h2>What can you ask?</h2>

      <ul>
        {suggestions.map((item) => (
          <li
            key={item}
            style={{
              cursor: "pointer",
              color: "#1565c0",
            }}
            onClick={() => setQuestion(item)}
            
          >
            {item}
          </li>
        ))}
      </ul>

      <hr />

      <h2>Ask a Question</h2>

      <textarea
        rows={5}
        style={{
          width: "100%",
          padding: 12,
          fontSize: 16,
        }}
        placeholder="Example: What are the contraindications of Aspirin?"
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
      />

      <br />
      <br />

      <button onClick={handleAsk} type ="button">
        Ask Assistant
      </button>

      {loading && (
        <p>
          Searching your documents and generating an answer...
        </p>
      )}

      {answer && (
        <>
          <hr />

          <h2>Answer</h2>

          <div
            style={{
              background: "#f5f5f5",
              padding: 20,
              borderRadius: 8,
            }}
          >
            {answer}
          </div>
        </>
      )}

      {retrieved.length > 0 && (
        <>
          <hr />

          <h2>Retrieved Context</h2>

          <p>
            These are the document chunks that were retrieved
            from ChromaDB before Gemini generated the answer.
          </p>


          {retrieved.map((doc, index) => (
            <div
              key={index}
              style={{
                border: "1px solid #ddd",
                borderRadius: 8,
                padding: 15,
                marginBottom: 15,
              }}
            >
              <p>
                <strong>Similarity Distance:</strong>{" "}
                {doc.distance.toFixed(4)}
              </p>

              <p>
                <strong>Source:</strong>{" "}
                {doc.meta?.source}
              </p>

              <pre
                style={{
                  whiteSpace: "pre-wrap",
                  fontFamily: "inherit",
                }}
              >
                {doc.text}
              </pre>
            </div>
          ))}
        </>
      )}

      {history.length > 0 && (
        <>
          <hr />

          <h2>Recent Questions</h2>

          {history.map((item, i) => (
            <div
              key={i}
              style={{
                marginBottom: 20,
              }}
            >
              <strong>Q:</strong> {item.question}

              <br />

              <strong>A:</strong>{" "}
              {item.answer.substring(0, 180)}
              ...
            </div>
          ))}
        </>
      )}
    </div>
  );
}

export default App;