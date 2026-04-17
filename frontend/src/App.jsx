import React, { useEffect, useMemo, useState } from 'react'
import {
  clearAuthToken,
  createStudyPlan,
  evaluateQuiz,
  generateQuiz,
  getDashboard,
  getLearningPath,
  getProfile,
  getRecommendations,
  getStudyPlan,
  login,
  setAuthToken,
  signup,
  studyQuery,
  submitFeedback,
  updateProfile,
  uploadDocuments,
} from './api'
import './App.css'

const modeOptions = [
  { value: 'auto', label: 'Auto Mentor Intent' },
  { value: 'summarization', label: 'Summarization' },
  { value: 'deep_explanation', label: 'Deep Explanation' },
  { value: 'revision', label: 'Revision' },
  { value: 'testing', label: 'Testing' },
  { value: 'interview', label: 'Interview Simulation' },
  { value: 'qa', label: 'Focused Q&A' },
]

function App() {
  const [authMode, setAuthMode] = useState('login')
  const [authForm, setAuthForm] = useState({
    name: '',
    email: '',
    password: '',
    goals: '',
    preferred_learning_style: 'mixed',
    pace: 'balanced',
  })
  const [user, setUser] = useState(null)
  const [profile, setProfile] = useState(null)
  const [dashboard, setDashboard] = useState(null)
  const [recommendations, setRecommendations] = useState(null)
  const [learningPath, setLearningPath] = useState([])
  const [plan, setPlan] = useState(null)
  const [statusMsg, setStatusMsg] = useState('')
  const [authLoading, setAuthLoading] = useState(false)
  const [deepFocusMode, setDeepFocusMode] = useState(false)

  const [selectedFiles, setSelectedFiles] = useState([])
  const [uploading, setUploading] = useState(false)
  const [uploadResult, setUploadResult] = useState(null)

  const [queryForm, setQueryForm] = useState({
    question: '',
    section: '',
    top_k: 5,
    mode: 'auto',
    summary_style: 'detailed',
    quiz_type: 'mcq',
    difficulty: 'adaptive',
    revision_requested: false,
  })
  const [studyResult, setStudyResult] = useState(null)
  const [asking, setAsking] = useState(false)

  const [planForm, setPlanForm] = useState({
    goal: 'Finish uploaded material with retention and interview readiness',
    days: 10,
    hours_per_day: 2,
    cadence: 'daily',
  })
  const [creatingPlan, setCreatingPlan] = useState(false)

  const [feedbackForm, setFeedbackForm] = useState({
    topic: '',
    score: 0,
    out_of: 10,
    skipped_topics: '',
    repeated_questions: '',
  })
  const [feedbackResult, setFeedbackResult] = useState(null)
  const [quizForm, setQuizForm] = useState({ topic: '', quiz_type: 'mcq', difficulty: 'adaptive', num_questions: 5 })
  const [quizData, setQuizData] = useState(null)
  const [quizAnswers, setQuizAnswers] = useState([])
  const [quizEval, setQuizEval] = useState(null)
  const [quizLoading, setQuizLoading] = useState(false)

  const topMatch = useMemo(() => {
    if (!studyResult || !Array.isArray(studyResult.retrieved) || studyResult.retrieved.length === 0) {
      return null
    }
    return studyResult.retrieved[0]
  }, [studyResult])

  const refreshInsights = async (userId) => {
    const [dash, rec, path, prof, planRes] = await Promise.all([
      getDashboard(userId),
      getRecommendations(userId),
      getLearningPath(userId),
      getProfile(userId),
      getStudyPlan(userId),
    ])
    setDashboard(dash)
    setRecommendations(rec)
    setLearningPath(path.modules || [])
    setProfile(prof.profile || null)
    setPlan(planRes.plan || null)
  }

  useEffect(() => {
    const raw = localStorage.getItem('mentorflow_user')
    if (!raw) return
    try {
      const parsed = JSON.parse(raw)
      if (parsed?.id) {
        setUser(parsed)
        refreshInsights(parsed.id).catch((err) => setStatusMsg(err.message))
      }
    } catch {
      localStorage.removeItem('mentorflow_user')
    }
  }, [])

  const onAuthChange = (field, value) => {
    setAuthForm((prev) => ({ ...prev, [field]: value }))
  }

  const handleAuth = async (e) => {
    e.preventDefault()
    setAuthLoading(true)
    setStatusMsg('')
    try {
      const payload = {
        email: authForm.email,
        password: authForm.password,
      }

      let data
      if (authMode === 'signup') {
        data = await signup({
          ...payload,
          name: authForm.name,
          goals: authForm.goals,
          preferred_learning_style: authForm.preferred_learning_style,
          pace: authForm.pace,
        })
      } else {
        data = await login(payload)
      }

      setUser(data.user)
      setProfile(data.profile)
      setAuthToken(data.token)
      localStorage.setItem('mentorflow_user', JSON.stringify(data.user))
      await refreshInsights(data.user.id)
      setStatusMsg('Welcome back. Your personalized learning profile is active.')
    } catch (err) {
      setStatusMsg(err.message || 'Authentication failed')
    }
    setAuthLoading(false)
  }

  const handleLogout = () => {
    setUser(null)
    setProfile(null)
    setDashboard(null)
    setRecommendations(null)
    setLearningPath([])
    setPlan(null)
    setStudyResult(null)
    setQuizData(null)
    setQuizEval(null)
    localStorage.removeItem('mentorflow_user')
    clearAuthToken()
  }

  const handleProfileSave = async () => {
    if (!user || !profile) return
    try {
      const res = await updateProfile(user.id, {
        goals: profile.goals,
        strengths: profile.strengths || [],
        weaknesses: profile.weaknesses || [],
        pace: profile.pace,
        preferred_learning_style: profile.preferred_learning_style,
        preferred_modes: profile.preferred_modes || [],
      })
      setProfile(res.profile)
      setStatusMsg('Learning profile updated.')
    } catch (err) {
      setStatusMsg(err.message)
    }
  }

  const handleUpload = async (e) => {
    e.preventDefault()
    if (!user) return
    setUploading(true)
    setStatusMsg('')
    try {
      const data = await uploadDocuments(user.id, selectedFiles)
      setUploadResult(data)
      await refreshInsights(user.id)
      setStatusMsg('Documents indexed. Your learning path has evolved.')
    } catch (err) {
      setStatusMsg(err.message || 'Upload failed')
    }
    setUploading(false)
  }

  const handleAsk = async (e) => {
    e.preventDefault()
    if (!user) return
    setAsking(true)
    setStatusMsg('')
    try {
      const data = await studyQuery({
        ...queryForm,
        user_id: user.id,
        top_k: Number(queryForm.top_k || 5),
      })
      setStudyResult(data)
      await refreshInsights(user.id)
    } catch (err) {
      setStatusMsg(err.message || 'Query failed')
    }
    setAsking(false)
  }

  const handlePlan = async (e) => {
    e.preventDefault()
    if (!user) return
    setCreatingPlan(true)
    setStatusMsg('')
    try {
      const data = await createStudyPlan({
        user_id: user.id,
        goal: planForm.goal,
        days: Number(planForm.days),
        hours_per_day: Number(planForm.hours_per_day),
        cadence: planForm.cadence,
      })
      setPlan(data.plan)
      setStatusMsg('Adaptive study plan generated.')
    } catch (err) {
      setStatusMsg(err.message)
    }
    setCreatingPlan(false)
  }

  const handleFeedback = async (e) => {
    e.preventDefault()
    if (!user) return
    setStatusMsg('')
    try {
      const data = await submitFeedback({
        user_id: user.id,
        topic: feedbackForm.topic,
        score: Number(feedbackForm.score),
        out_of: Number(feedbackForm.out_of),
        skipped_topics: feedbackForm.skipped_topics
          .split(',')
          .map((x) => x.trim())
          .filter(Boolean),
        repeated_questions: feedbackForm.repeated_questions
          .split(',')
          .map((x) => x.trim())
          .filter(Boolean),
      })
      setFeedbackResult(data)
      await refreshInsights(user.id)
      setStatusMsg('Feedback recorded. Difficulty and review schedule adapted.')
    } catch (err) {
      setStatusMsg(err.message)
    }
  }

  const handleGenerateQuiz = async (e) => {
    e.preventDefault()
    if (!user) return
    setQuizLoading(true)
    setStatusMsg('')
    setQuizEval(null)
    try {
      const data = await generateQuiz({
        user_id: user.id,
        topic: quizForm.topic,
        quiz_type: quizForm.quiz_type,
        difficulty: quizForm.difficulty,
        num_questions: Number(quizForm.num_questions || 5),
      })
      setQuizData(data)
      setQuizAnswers(Array.from({ length: (data.questions || []).length }, () => ''))
    } catch (err) {
      setStatusMsg(err.message || 'Failed to generate quiz')
    }
    setQuizLoading(false)
  }

  const handleEvaluateQuiz = async () => {
    if (!user || !quizData?.questions?.length) return
    setStatusMsg('')
    try {
      const data = await evaluateQuiz({
        user_id: user.id,
        topic: quizForm.topic,
        quiz: quizData.questions,
        answers: quizAnswers,
      })
      setQuizEval(data)
      await refreshInsights(user.id)
    } catch (err) {
      setStatusMsg(err.message || 'Failed to evaluate quiz')
    }
  }

  if (!user) {
    return (
      <div className="authShell">
        <div className="authCard">
          <h1>MentorFlow</h1>
          <p className="lead">Static books become adaptive learning journeys.</p>

          <div className="switchRow">
            <button
              type="button"
              className={authMode === 'login' ? 'active' : ''}
              onClick={() => setAuthMode('login')}
            >
              Log In
            </button>
            <button
              type="button"
              className={authMode === 'signup' ? 'active' : ''}
              onClick={() => setAuthMode('signup')}
            >
              Sign Up
            </button>
          </div>

          <form onSubmit={handleAuth} className="gridForm">
            {authMode === 'signup' && (
              <>
                <label>
                  Name
                  <input value={authForm.name} onChange={(e) => onAuthChange('name', e.target.value)} required />
                </label>
                <label>
                  Goal
                  <input
                    value={authForm.goals}
                    onChange={(e) => onAuthChange('goals', e.target.value)}
                    placeholder="e.g., finish Operating Systems in 10 days"
                  />
                </label>
                <label>
                  Learning Style
                  <select
                    value={authForm.preferred_learning_style}
                    onChange={(e) => onAuthChange('preferred_learning_style', e.target.value)}
                  >
                    <option value="mixed">Mixed</option>
                    <option value="visual">Visual</option>
                    <option value="conceptual">Conceptual</option>
                    <option value="hands_on">Hands-on</option>
                  </select>
                </label>
                <label>
                  Pace
                  <select value={authForm.pace} onChange={(e) => onAuthChange('pace', e.target.value)}>
                    <option value="slow">Slow</option>
                    <option value="balanced">Balanced</option>
                    <option value="fast">Fast</option>
                  </select>
                </label>
              </>
            )}

            <label>
              Email
              <input type="email" value={authForm.email} onChange={(e) => onAuthChange('email', e.target.value)} required />
            </label>
            <label>
              Password
              <input
                type="password"
                value={authForm.password}
                onChange={(e) => onAuthChange('password', e.target.value)}
                required
              />
            </label>

            <button type="submit" disabled={authLoading} className="primaryBtn">
              {authLoading ? 'Please wait...' : authMode === 'signup' ? 'Create Profile' : 'Enter MentorFlow'}
            </button>
          </form>

          {statusMsg && <p className="statusMsg">{statusMsg}</p>}
        </div>
      </div>
    )
  }

  return (
    <div className="appShell">
      <header className="hero">
        <div>
          <h1>MentorFlow</h1>
          <p className="lead">
            A mentor that understands you. A system that adapts to you. A journey that evolves with you.
          </p>
        </div>
        <div className="heroActions">
          <span className="userTag">{user.name}</span>
          <button type="button" onClick={() => setDeepFocusMode((v) => !v)}>
            {deepFocusMode ? 'Exit Deep Focus' : 'Deep Focus Mode'}
          </button>
          <button type="button" onClick={handleLogout}>Logout</button>
        </div>
      </header>

      {statusMsg && <p className="statusMsg inline">{statusMsg}</p>}

      {!deepFocusMode && (
      <section className="gridTwo">
        <article className="panel">
          <h2>Learning Profile</h2>
          {profile && (
            <div className="gridForm compact">
              <label>
                Goals
                <textarea
                  value={profile.goals || ''}
                  onChange={(e) => setProfile((p) => ({ ...p, goals: e.target.value }))}
                />
              </label>
              <label>
                Pace
                <select
                  value={profile.pace || 'balanced'}
                  onChange={(e) => setProfile((p) => ({ ...p, pace: e.target.value }))}
                >
                  <option value="slow">Slow</option>
                  <option value="balanced">Balanced</option>
                  <option value="fast">Fast</option>
                </select>
              </label>
              <label>
                Style
                <input
                  value={profile.preferred_learning_style || ''}
                  onChange={(e) => setProfile((p) => ({ ...p, preferred_learning_style: e.target.value }))}
                />
              </label>
              <button type="button" onClick={handleProfileSave} className="primaryBtn">Save Profile</button>
            </div>
          )}

          {dashboard?.metrics && (
            <div className="metrics">
              <div><strong>Docs:</strong> {dashboard.metrics.documents_uploaded}</div>
              <div><strong>Sessions:</strong> {dashboard.metrics.sessions}</div>
              <div><strong>Mastered:</strong> {dashboard.metrics.mastered_topics}</div>
              <div><strong>Weak Areas:</strong> {dashboard.metrics.weak_topics}</div>
              <div><strong>Recent Quiz Avg:</strong> {(dashboard.metrics.avg_recent_quiz_score * 100).toFixed(1)}%</div>
            </div>
          )}
        </article>

        <article className="panel">
          <h2>Upload Learning Sources</h2>
          <form onSubmit={handleUpload} className="gridForm compact">
            <input
              type="file"
              multiple
              accept=".pdf,.txt"
              onChange={(e) => setSelectedFiles(Array.from(e.target.files || []))}
            />
            <button type="submit" disabled={uploading || selectedFiles.length === 0} className="primaryBtn">
              {uploading ? 'Indexing...' : 'Upload + Build Modules'}
            </button>
          </form>

          {uploadResult && (
            <div className="softCard">
              <p><strong>Chunks Added:</strong> {uploadResult.total_chunks_added}</p>
              <p><strong>User Index Size:</strong> {uploadResult.document_count}</p>
              <p><strong>Modules Created:</strong> {(uploadResult.learning_path_modules || []).length}</p>
            </div>
          )}
        </article>
      </section>
      )}

      <section className="panel">
        <h2>Ask Your Mentor</h2>
        <form onSubmit={handleAsk} className="queryGrid">
          <label className="full">
            Query
            <input
              value={queryForm.question}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, question: e.target.value }))}
              placeholder="Explain this chapter simply and test me after"
              required
            />
          </label>

          <label>
            Mode
            <select value={queryForm.mode} onChange={(e) => setQueryForm((prev) => ({ ...prev, mode: e.target.value }))}>
              {modeOptions.map((m) => (
                <option key={m.value} value={m.value}>{m.label}</option>
              ))}
            </select>
          </label>

          <label>
            Summary Style
            <select
              value={queryForm.summary_style}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, summary_style: e.target.value }))}
            >
              <option value="short">Short</option>
              <option value="detailed">Detailed</option>
              <option value="visual">Visual</option>
            </select>
          </label>

          <label>
            Quiz Type
            <select
              value={queryForm.quiz_type}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, quiz_type: e.target.value }))}
            >
              <option value="mcq">MCQ</option>
              <option value="subjective">Subjective</option>
              <option value="flashcards">Flashcards</option>
            </select>
          </label>

          <label>
            Difficulty
            <select
              value={queryForm.difficulty}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, difficulty: e.target.value }))}
            >
              <option value="adaptive">Adaptive</option>
              <option value="easy">Easy</option>
              <option value="medium">Medium</option>
              <option value="hard">Hard</option>
            </select>
          </label>

          <label>
            Section (optional)
            <input
              value={queryForm.section}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, section: e.target.value }))}
              placeholder="Chapter 2"
            />
          </label>

          <label>
            Top K
            <input
              type="number"
              min="1"
              max="12"
              value={queryForm.top_k}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, top_k: Number(e.target.value || 5) }))}
            />
          </label>

          <label className="checkRow">
            <input
              type="checkbox"
              checked={queryForm.revision_requested}
              onChange={(e) => setQueryForm((prev) => ({ ...prev, revision_requested: e.target.checked }))}
            />
            Force revision mode
          </label>

          <button type="submit" className="primaryBtn" disabled={asking}>
            {asking ? 'Thinking with context...' : 'Mentor Me'}
          </button>
        </form>

        {studyResult && (
          <div className="resultBox">
            <p><strong>Intent:</strong> {studyResult.intent?.intent}</p>
            <h3>Mentor Response</h3>
            <p className="answer">{studyResult.answer}</p>
            <p className="nudge"><strong>Next Step:</strong> {studyResult.mentor_next_step}</p>

            {topMatch && (
              <div className="softCard">
                <p><strong>Top Source:</strong> {topMatch.meta?.source}</p>
                <p><strong>Chapter:</strong> {topMatch.meta?.chapter}</p>
                <p><strong>Page:</strong> {topMatch.meta?.page}</p>
                <p>{topMatch.text}</p>
              </div>
            )}
          </div>
        )}
      </section>

      {!deepFocusMode && (
      <section className="panel">
        <h2>Quiz Practice and Evaluation</h2>
        <form onSubmit={handleGenerateQuiz} className="queryGrid">
          <label className="full">
            Topic
            <input
              value={quizForm.topic}
              onChange={(e) => setQuizForm((prev) => ({ ...prev, topic: e.target.value }))}
              placeholder="e.g., OS scheduling"
              required
            />
          </label>
          <label>
            Type
            <select
              value={quizForm.quiz_type}
              onChange={(e) => setQuizForm((prev) => ({ ...prev, quiz_type: e.target.value }))}
            >
              <option value="mcq">MCQ</option>
              <option value="subjective">Subjective</option>
              <option value="flashcards">Flashcards</option>
            </select>
          </label>
          <label>
            Difficulty
            <select
              value={quizForm.difficulty}
              onChange={(e) => setQuizForm((prev) => ({ ...prev, difficulty: e.target.value }))}
            >
              <option value="adaptive">Adaptive</option>
              <option value="easy">Easy</option>
              <option value="medium">Medium</option>
              <option value="hard">Hard</option>
            </select>
          </label>
          <label>
            Questions
            <input
              type="number"
              min="1"
              max="10"
              value={quizForm.num_questions}
              onChange={(e) => setQuizForm((prev) => ({ ...prev, num_questions: Number(e.target.value || 5) }))}
            />
          </label>
          <button type="submit" className="primaryBtn" disabled={quizLoading}>
            {quizLoading ? 'Generating...' : 'Generate Quiz'}
          </button>
        </form>

        {quizData?.questions?.length > 0 && (
          <div className="resultBox">
            {quizData.questions.map((q, idx) => (
              <div key={q.id ?? `${q.question}-${idx}`} className="softCard">
                <p><strong>Q{idx + 1}.</strong> {q.question}</p>
                {Array.isArray(q.options) && q.options.length > 0 && (
                  <div className="muted">Options: {q.options.join(', ')}</div>
                )}
                <input
                  placeholder="Your answer"
                  value={quizAnswers[idx] || ''}
                  onChange={(e) => {
                    const next = [...quizAnswers]
                    next[idx] = e.target.value
                    setQuizAnswers(next)
                  }}
                />
              </div>
            ))}
            <button type="button" className="primaryBtn" onClick={handleEvaluateQuiz}>Evaluate Answers</button>
          </div>
        )}

        {quizEval && (
          <div className="softCard">
            <p><strong>Score:</strong> {quizEval.correct}/{quizEval.total} ({(quizEval.score_ratio * 100).toFixed(1)}%)</p>
          </div>
        )}
      </section>
      )}

      {!deepFocusMode && (
      <section className="gridTwo">
        <article className="panel">
          <h2>Adaptive Study Plan</h2>
          <form onSubmit={handlePlan} className="gridForm compact">
            <label>
              Goal
              <input
                value={planForm.goal}
                onChange={(e) => setPlanForm((p) => ({ ...p, goal: e.target.value }))}
              />
            </label>
            <label>
              Days
              <input
                type="number"
                min="1"
                max="120"
                value={planForm.days}
                onChange={(e) => setPlanForm((p) => ({ ...p, days: Number(e.target.value || 10) }))}
              />
            </label>
            <label>
              Hours / day
              <input
                type="number"
                step="0.5"
                min="0.5"
                max="12"
                value={planForm.hours_per_day}
                onChange={(e) => setPlanForm((p) => ({ ...p, hours_per_day: Number(e.target.value || 2) }))}
              />
            </label>
            <button type="submit" disabled={creatingPlan} className="primaryBtn">
              {creatingPlan ? 'Planning...' : 'Generate Plan'}
            </button>
          </form>

          {plan?.plan?.slice(0, 4).map((day) => (
            <div key={day.day} className="softCard">
              <p><strong>Day {day.day}</strong> ({day.total_minutes} min)</p>
              {(day.tasks || []).slice(0, 3).map((task) => (
                <p key={`${day.day}-${task.topic}-${task.mode}`} className="muted">• {task.topic} ({task.mode})</p>
              ))}
            </div>
          ))}
        </article>

        <article className="panel">
          <h2>Mentor Recommendations</h2>
          {recommendations && (
            <>
              <p className="nudge">{recommendations.mentor_nudge}</p>
              <h4>What to study next</h4>
              {(recommendations.suggest_next_topics || []).map((topic) => (
                <p key={topic} className="muted">• {topic}</p>
              ))}
              <h4>Memory reinforcement</h4>
              {(recommendations.reinforcement_questions || []).map((q) => (
                <p key={q} className="muted">• {q}</p>
              ))}
              {(recommendations.review_due || []).length > 0 && (
                <>
                  <h4>Due for spaced revision</h4>
                  {recommendations.review_due.map((x) => (
                    <p key={x.topic} className="muted">• {x.topic} (mastery {(x.mastery * 100).toFixed(0)}%)</p>
                  ))}
                </>
              )}
            </>
          )}
        </article>
      </section>
      )}

      {!deepFocusMode && (
      <section className="gridTwo">
        <article className="panel">
          <h2>Learning Path Modules</h2>
          {(learningPath || []).slice(0, 12).map((m) => (
            <div className="softCard" key={`${m.source}-${m.chapter}-${m.topic}`}>
              <p><strong>{m.topic}</strong> ({m.source})</p>
              <p className="muted">Mastery: {(Number(m.mastery || 0) * 100).toFixed(0)}%</p>
              <p className="muted">Concepts: {(m.concepts || []).slice(0, 5).join(', ') || 'N/A'}</p>
            </div>
          ))}
        </article>

        <article className="panel">
          <h2>Performance Feedback Loop</h2>
          <form onSubmit={handleFeedback} className="gridForm compact">
            <label>
              Topic
              <input
                value={feedbackForm.topic}
                onChange={(e) => setFeedbackForm((f) => ({ ...f, topic: e.target.value }))}
                required
              />
            </label>
            <label>
              Score
              <input
                type="number"
                value={feedbackForm.score}
                onChange={(e) => setFeedbackForm((f) => ({ ...f, score: e.target.value }))}
                required
              />
            </label>
            <label>
              Out Of
              <input
                type="number"
                value={feedbackForm.out_of}
                onChange={(e) => setFeedbackForm((f) => ({ ...f, out_of: e.target.value }))}
                required
              />
            </label>
            <label>
              Skipped Topics (comma separated)
              <input
                value={feedbackForm.skipped_topics}
                onChange={(e) => setFeedbackForm((f) => ({ ...f, skipped_topics: e.target.value }))}
              />
            </label>
            <label>
              Repeated Questions (comma separated)
              <input
                value={feedbackForm.repeated_questions}
                onChange={(e) => setFeedbackForm((f) => ({ ...f, repeated_questions: e.target.value }))}
              />
            </label>
            <button type="submit" className="primaryBtn">Update Adaptive Model</button>
          </form>

          {feedbackResult && (
            <div className="softCard">
              <p><strong>Score Ratio:</strong> {(feedbackResult.score_ratio * 100).toFixed(1)}%</p>
              <p><strong>Next Review:</strong> {feedbackResult.spaced_repetition?.next_review}</p>
              <p><strong>Interval:</strong> {feedbackResult.spaced_repetition?.interval_days} day(s)</p>
              <p><strong>Mastery:</strong> {(Number(feedbackResult.mastery || 0) * 100).toFixed(1)}%</p>
            </div>
          )}
        </article>
      </section>
      )}
    </div>
  )
}

export default App
