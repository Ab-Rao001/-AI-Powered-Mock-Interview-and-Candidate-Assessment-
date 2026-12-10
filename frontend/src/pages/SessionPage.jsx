import { useEffect, useRef, useState } from 'react'
import { request } from '../lib/api'
import { PageTitle, Empty } from '../components/ui'
import { INITIALS } from '../lib/panel'

export default function SessionPage({ interview, onChange, onEnd, onComplete, onError }) {
  const questions = interview.questions || []
  const [index, setIndex] = useState(() => Math.max(0, questions.findIndex(question => !question.response)))
  // Drafts are kept per question, so a typed answer is never lost when a follow-up appears.
  const [drafts, setDrafts] = useState({})
  const [seconds, setSeconds] = useState(0)
  const [saving, setSaving] = useState(false)
  const [paused, setPaused] = useState(interview.raw_status === 'paused')
  const [pauseBusy, setPauseBusy] = useState(false)
  const [speech, setSpeech] = useState('')
  const [voiceMeta, setVoiceMeta] = useState({})
  const recorderRef = useRef(null)
  // The first questions are ready at once; while the AI writes the rest, the server says "writing".
  const writing = interview.questions_status === 'writing'
  // A panel interview: several members take turns, and each can cross-question an answer.
  const isPanel = interview.interview_format === 'panel'
  const members = interview.panel || []
  const [waiting, setWaiting] = useState(false)
  useEffect(() => () => { const rec = recorderRef.current; if (rec && rec.state !== 'inactive') { rec.onstop = null; rec.stop(); rec.stream.getTracks().forEach(t => t.stop()) } }, [])
  const current = questions[index]
  const answer = current ? drafts[current.id] ?? current.response?.answer_text ?? '' : ''
  const setAnswer = value => { if (current) setDrafts(d => ({ ...d, [current.id]: value })) }
  const stopRecording = () => { const rec = recorderRef.current; if (rec && rec.state !== 'inactive') rec.stop() }
  const goTo = next => { stopRecording(); setIndex(next); setSeconds(0); setSpeech('') }
  useEffect(() => { if (paused) return undefined; const t = setInterval(() => setSeconds(s => s + 1), 1000); return () => clearInterval(t) }, [paused])
  // While questions are being written, check every few seconds and add new ones as they arrive. If the candidate
  // has already answered the last ready question, move on to the next one, or finish when no more will come.
  // One timer for the whole wait (the clock re-renders every second); it reads current values from a ref.
  const latest = useRef({})
  useEffect(() => { latest.current = { waiting, index, count: questions.length, onChange, onComplete, goTo } })
  useEffect(() => {
    if (!writing) return undefined
    let stopped = false
    const t = setInterval(async () => {
      try {
        const fresh = await request(`/interviews/${interview.id}`)
        const now = latest.current
        if (stopped) return
        const arrived = (fresh.questions || []).length > now.count
        if (fresh.questions_status === 'writing' && !arrived) return
        now.onChange(fresh)
        if (now.waiting) {
          setWaiting(false)
          if (arrived) now.goTo(now.index + 1)
          else now.onComplete()
        }
      } catch { /* try again on the next tick */ }
    }, 4000)
    return () => { stopped = true; clearInterval(t) }
  }, [writing, interview.id])
  const submit = async () => {
    if (!current || answer.trim().length < 2) { onError('Write at least a short answer before continuing.'); return }
    setSaving(true); onError('')
    try {
      const result = await request(`/interviews/${interview.id}/answers`, { method: 'POST', body: JSON.stringify({ question_id: current.id, answer_text: answer.trim(), answer_mode: interview.answer_mode, duration_seconds: seconds, ...(voiceMeta[current.id] ? { pauses: voiceMeta[current.id].pauses, speaking_seconds: voiceMeta[current.id].speaking_seconds, transcript_confidence: voiceMeta[current.id].confidence } : {}) }) })
      let nextQuestions = [...questions]
      nextQuestions[index] = { ...current, response: { ...(current.response || {}), answer_text: answer.trim() } }
      if (result.follow_up) nextQuestions.splice(index + 1, 0, result.follow_up)
      const next = { ...interview, questions: nextQuestions, answered_count: (interview.answered_count || 0) + (current.response ? 0 : 1) }
      onChange(next)
      if (index < nextQuestions.length - 1) goTo(index + 1)
      else if (writing) setWaiting(true)
      else { onComplete() }
    } catch (e) { onError(e.message) } finally { setSaving(false) }
  }
  // Voice answers: record in the browser, transcribe on the server with Whisper. The audio is not stored.
  const startVoice = async () => {
    if (speech === 'Recording…') { stopRecording(); return }
    if (speech) return
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { startBrowserVoice(); return }
    let stream
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch { onError('Microphone access was blocked. Allow it in the browser, or type your answer.'); return }
    const questionId = current.id
    const chunks = []
    const recorder = new MediaRecorder(stream)
    recorderRef.current = recorder
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data) }
    recorder.onstop = async () => {
      stream.getTracks().forEach(t => t.stop())
      recorderRef.current = null
      if (!chunks.length) { setSpeech(''); return }
      setSpeech('Transcribing…'); onError('')
      try {
        const data = new FormData(); data.append('audio', new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }), 'answer.webm')
        const result = await request(`/interviews/${interview.id}/transcribe`, { method: 'POST', body: data })
        setDrafts(d => ({ ...d, [questionId]: [d[questionId], result.text].filter(Boolean).join(' ').trim() }))
        setVoiceMeta(m => ({ ...m, [questionId]: { pauses: [...(m[questionId]?.pauses || []), ...result.pauses], speaking_seconds: (m[questionId]?.speaking_seconds || 0) + result.speaking_seconds, confidence: result.confidence } }))
      } catch (e) {
        if (e.status === 503) { onError('Server speech recognition is unavailable; using the browser instead.'); startBrowserVoice() } else onError(e.message)
      } finally { setSpeech(s => s === 'Transcribing…' ? '' : s) }
    }
    recorder.start(); setSpeech('Recording…')
  }
  const startBrowserVoice = () => {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!Recognition) { onError('Speech recognition is not supported by this browser. You can type your answer instead.'); return }
    const recognition = new Recognition(); recognition.lang = 'en-US'; recognition.interimResults = true
    recognition.onresult = event => { const transcript = Array.from(event.results).map(result => result[0].transcript).join(''); setAnswer(transcript) }
    recognition.onerror = event => onError(`Microphone transcription stopped: ${event.error}`)
    recognition.onend = () => setSpeech('')
    recognition.start(); setSpeech('Listening…')
  }
  // In a panel each member reads their questions in a voice of their own, where the browser has several English voices.
  const voiceFor = key => {
    const voices = window.speechSynthesis.getVoices().filter(v => v.lang?.toLowerCase().startsWith('en'))
    if (!isPanel || !voices.length) return null
    return voices[Math.max(0, members.findIndex(m => m.key === key)) % voices.length]
  }
  const askQuestion = () => { if (!current) return; if (!window.speechSynthesis) { onError('Text-to-speech is not available in this browser.'); return } window.speechSynthesis.cancel(); const utterance = new SpeechSynthesisUtterance(current.question_text); const voice = voiceFor(current.panelist); if (voice) utterance.voice = voice; window.speechSynthesis.speak(utterance) }
  const togglePause = async () => {
    setPauseBusy(true); onError('')
    try { const updated = await request(`/interviews/${interview.id}/${paused ? 'start' : 'pause'}`, { method: 'POST' }); onChange(updated); setPaused(!paused) }
    catch (e) { onError(e.message) } finally { setPauseBusy(false) }
  }
  if (!current) return <div className="panel"><Empty title="No questions are available" text="Return to setup and create a new session."/></div>
  const lastReady = index === questions.length - 1
  const answered = questions.filter(q => q.response).length
  // Main questions are numbered on their own, so a follow-up never shifts the numbers of the questions after it.
  const numbers = {}
  questions.filter(q => !q.is_followup).forEach((q, i) => { numbers[q.id] = i + 1 })
  const mainCount = Object.keys(numbers).length
  const followLabel = isPanel ? 'Cross-question' : 'Follow-up'
  const label = q => q.is_followup ? followLabel : `Question ${numbers[q.id]}`
  return <><PageTitle eyebrow={`${interview.role_name} · ${isPanel ? 'Panel interview' : interview.interview_type}`} title="Your interview" description="Take a breath, gather your thoughts, and answer in your own words." action={<div className="session-header-actions"><button className="button secondary" onClick={togglePause} disabled={pauseBusy}>{pauseBusy ? 'Updating…' : paused ? 'Resume' : 'Pause'}</button><button className="button quiet" onClick={onEnd}>End session</button><div className="session-clock">◷ &nbsp;{String(Math.floor(seconds / 60)).padStart(2, '0')}:{String(seconds % 60).padStart(2, '0')}</div></div>}/><div className="session-layout"><div className="session-main">{paused && <div className="notice">Session paused. Your submitted answers are saved. Resume when you are ready.</div>}<div className="session-progress"><div><b>{label(current)}{current.is_followup ? '' : ` of ${writing ? Math.max(mainCount, interview.planned_questions || 0) : mainCount}`}</b><span>{answered} submitted</span></div><div className="meter"><i style={{ width: `${Math.max(8, answered / Math.max(questions.length, 1) * 100)}%` }}/></div></div>{isPanel && members.length > 0 && <div className="panel-strip" aria-label="Interview panel">{members.map(m => <div key={m.key} className={`panel-seat ${!waiting && current.panelist === m.key ? 'speaking' : ''}`} aria-current={!waiting && current.panelist === m.key ? 'true' : undefined}><span className="panel-avatar" aria-hidden="true">{INITIALS[m.key] || m.title[0]}</span><small>{m.title}</small></div>)}</div>}{waiting ? <section className="panel question-panel waiting-panel"><span className="live-spinner" aria-hidden="true"/><div><h2>{isPanel ? 'The next panel member is preparing…' : 'Writing your next question…'}</h2><p className="muted">Your answer is saved. The AI is still writing the remaining questions for this interview; the next one appears here automatically.</p></div></section> : <><section className="panel question-panel"><div className="question-meta">{current.panelist_title && <span className="chip panel-chip">{current.panelist_title}</span>}<span className="chip">{current.category || interview.interview_type}</span>{current.is_followup && <span className="chip follow-chip">{followLabel}</span>}<button className="text-button" onClick={askQuestion}>🔊 Listen to question</button></div><h2>{current.question_text}</h2>{current.code_example && <pre className="code-example">{current.code_example}</pre>}{current.category === 'Current Affairs' && current.source_title ? <p className="muted">Based on a news report: {current.source_title.split(': ')[0]}. The link is in your report afterwards.</p> : current.topic && <p className="muted">Topic: {current.topic}</p>}</section><section className="panel answer-panel"><div className="panel-heading"><div><h2>Your answer</h2><p>Your response is saved when you submit it.</p></div>{interview.answer_mode !== 'text' && <button className="button secondary" type="button" onClick={startVoice} disabled={speech === 'Transcribing…' || paused}>{speech === 'Recording…' ? '■ Stop and transcribe' : speech ? speech : '🎙 Record answer'}</button>}</div><textarea aria-label="Your answer" className={current.is_coding ? 'code-answer' : ''} spellCheck={!current.is_coding} value={answer} onChange={e => setAnswer(e.target.value)} rows={9} disabled={paused} placeholder="Organize your thoughts, then write your answer here…"/><div className="answer-foot"><span>{answer.trim() ? `${answer.trim().split(/\s+/).length} words` : 'Take your time'}</span><button className="button primary" onClick={submit} disabled={saving || paused || answer.trim().length < 2}>{saving ? 'Saving…' : lastReady && !writing ? 'Finish interview →' : 'Submit answer →'}</button></div></section></>}<div className="privacy-note">Practice feedback reflects the words you submit. Automated analysis is guidance and should not be treated as a measure of your personality or character.</div></div><aside className="panel session-side"><h3>Session progress</h3><p className="muted">{interview.role_name} · {interview.duration_minutes} min</p><div className="question-list">{questions.map((q, i) => <div key={q.id} className={`question-progress ${i === index ? 'current' : ''}`}><span>{q.response ? '✓' : String(i + 1).padStart(2, '0')}</span><div><b>{label(q)}</b><small>{q.panelist_title ? `${q.panelist_title} · ` : ''}{q.response ? 'Submitted' : i === index ? 'In progress' : 'Coming up'}</small></div></div>)}{writing && <div className="question-progress writing"><span>…</span><div><b>More questions</b><small>The AI is writing them now</small></div></div>}</div>{isPanel ? <div className="session-tip"><b>Facing a panel</b><p>Each member asks in turn and may cross-question you. Stay calm, give specific facts and examples, and defend your view with reasons.</p></div> : <div className="session-tip"><b>One answer at a time</b><p>Use a clear structure and a specific example where it fits.</p></div>}</aside></div></>
}
