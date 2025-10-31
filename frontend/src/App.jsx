import React, { useState } from 'react'
import { askQuestion } from './api'
import './App.css'

function App() {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      const data = await askQuestion(question)
      setResult(data)
    } catch (error) {
      console.error(error)
      setResult({ error: 'Failed to fetch answer' })
    }
    setLoading(false)
  }

  return (
    <div className="App">
      <h1>PharmaDoc RAG Assistant</h1>
      <form onSubmit={handleSubmit}>
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask a question about pharma documents"
          required
        />
        <button type="submit" disabled={loading}>
          {loading ? 'Asking...' : 'Ask'}
        </button>
      </form>
      {result && (
        <div className="result">
          <h2>Question: {result.question}</h2>
          {result.error ? (
            <p>{result.error}</p>
          ) : (
            <>
              <h3>Answer:</h3>
              <p>{result.answer}</p>
              <h3>Retrieved Documents:</h3>
              {result.retrieved.map((item, idx) => (
                <div key={idx} className="doc">
                  <p><strong>Source:</strong> {item.meta.source}</p>
                  <p><strong>Distance:</strong> {item.distance.toFixed(4)}</p>
                  <p>{item.text}</p>
                </div>
              ))}
              <h3>Generated Prompt:</h3>
              <pre>{result.prompt}</pre>
            </>
          )}
        </div>
      )}
    </div>
  )
}

export default App