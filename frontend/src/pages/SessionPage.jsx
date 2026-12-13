import { useEffect, useRef, useState } from 'react'
import { request } from '../lib/api'
import { PageTitle, Empty } from '../components/ui'
import { INITIALS } from '../lib/panel'
import { LiveRecorder, liveRecordingSupported } from '../lib/liveRecorder'
import CameraCoach from '../components/CameraCoach'
import { ASK_TOPIC } from '../lib/levels'
import { Check, ClockCounterClockwise, Microphone, Stop } from '../components/icons'

// Hands-free: after this much silence the answer is submitted; the countdown shows from COUNTDOWN_FROM.
const SUBMIT_AFTER = 5
const COUNTDOWN_FROM = 2
const HANDS_FREE_KEY = 'interviewai.handsFree'

export default function SessionPage({ interview, cameraAllowed = false, onChange, onEnd, onComplete, onError }) {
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
  // Live recording: pieces of the answer are transcribed while the candidate speaks (lib/liveRecorder.js).
  const liveRef = useRef(null)            // {recorder, questionId}
  const chainRef = useRef(Promise.resolve())  // transcriptions run in order
  const draftsRef = useRef({})
  const [pending, setPending] = useState(0)
  const [level, setLevel] = useState(null)
  const voiceAnswers = interview.answer_mode === 'voice'
  const canHandsFree = voiceAnswers && liveRecordingSupported() && Boolean(window.speechSynthesis)
  const [handsFree, setHandsFree] = useState(() => localStorage.getItem(HANDS_FREE_KEY) === '1')
  const [holding, setHolding] = useState(false)   // "I'm still thinking": no automatic submission until they speak again
  const autoSubmitting = useRef(false)
  // The first questions are ready at once; while the AI writes the rest, the server says "writing".
  const writing = interview.questions_status === 'writing'
  // A panel interview: several members take turns, and each can cross-question an answer.
  const isPanel = interview.interview_format === 'panel'
  const members = interview.panel || []
  const [waiting, setWaiting] = useState(false)
  useEffect(() => { draftsRef.current = drafts }, [drafts])
  const latestInterview = useRef(interview)
  useEffect(() => { latestInterview.current = interview }, [interview])
  useEffect(() => () => { window.speechSynthesis?.cancel(); liveRef.current?.recorder.stop() }, [])
  const current = questions[index]
  // Camera coaching (components/CameraCoach.jsx): the running tracker after the camera check, measuring each answer.
  const presenceRef = useRef(null)
  useEffect(() => { presenceRef.current?.beginSegment() }, [current?.id])
  const answer = current ? drafts[current.id] ?? current.response?.answer_text ?? '' : ''
  const setAnswer = value => { if (current) setDrafts(d => ({ ...d, [current.id]: value })) }
  const stopRecording = () => { const live = liveRef.current; liveRef.current = null; live?.recorder.stop(); setLevel(null) }
  const goTo = next => { window.speechSynthesis?.cancel(); stopRecording(); setIndex(next); setSeconds(0); setSpeech(''); setHolding(false) }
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
  // ``spoken``: the answer text and voice measurements of a hands-free answer, read after its last piece was transcribed.
  const submit = async (heard = null) => {
    const spoken = heard && typeof heard.text === 'string' ? heard : null  // never a click event
    const text = (spoken ? spoken.text : answer).trim()
    if (!current || text.length < 2) { onError('Write at least a short answer before continuing.'); return }
    setSaving(true); onError('')
    const meta = spoken ? spoken.meta : voiceMeta[current.id]
    const seen = presenceRef.current?.measure() ?? null
    try {
      const result = await request(`/interviews/${interview.id}/answers`, { method: 'POST', body: JSON.stringify({ question_id: current.id, answer_text: text, answer_mode: interview.answer_mode, duration_seconds: seconds, ...(meta ? { pauses: meta.pauses, speaking_seconds: meta.speaking_seconds, transcript_confidence: meta.confidence, volume_db: meta.volume_db ?? null, pitch_variation: meta.pitch_variation ?? null } : {}), ...(seen ? { presence: seen } : {}) }) })
      // The interview as it is now: questions written while this answer was spoken or saved must not be lost.
      const fresh = latestInterview.current
      const at = Math.max(0, fresh.questions.findIndex(q => q.id === current.id))
      let nextQuestions = [...fresh.questions]
      nextQuestions[at] = { ...current, response: { ...(current.response || {}), answer_text: text } }
      if (result.follow_up) nextQuestions.splice(at + 1, 0, result.follow_up)
      const next = { ...fresh, questions: nextQuestions, answered_count: (fresh.answered_count || 0) + (current.response ? 0 : 1) }
      onChange(next)
      if (at < nextQuestions.length - 1) goTo(at + 1)
      else if (fresh.questions_status === 'writing') setWaiting(true)
      else { onComplete() }
      return true
    } catch (e) { onError(e.message); return false } finally { setSaving(false) }
  }
  // Voice answers: the microphone is read in the browser and each piece of the answer is transcribed on the server
  // with Whisper as soon as the candidate pauses, so the text appears while they speak. The audio is not stored.
  const metaRef = useRef({})
  const addMeta = (questionId, change) => {
    const before = metaRef.current[questionId] || { pauses: [], speaking_seconds: 0, confidence: 1, weight: 0 }
    metaRef.current = { ...metaRef.current, [questionId]: change(before) }
    setVoiceMeta(metaRef.current)
  }
  const transcribePiece = (questionId, questionText, piece) => {
    chainRef.current = chainRef.current.then(async () => {
      setPending(n => n + 1)
      try {
        const data = new FormData()
        data.append('audio', piece.audio, 'piece.wav')
        data.append('prompt', `${questionText} ${draftsRef.current[questionId] || ''}`)
        const result = await request(`/interviews/${interview.id}/transcribe`, { method: 'POST', body: data })
        const joined = [draftsRef.current[questionId], result.text].filter(Boolean).join(' ').trim()
        draftsRef.current = { ...draftsRef.current, [questionId]: joined }
        setDrafts(d => ({ ...d, [questionId]: joined }))
        addMeta(questionId, m => {
          const weight = m.weight + Math.max(result.speaking_seconds, 0.1)
          return { ...m, pauses: [...m.pauses, ...result.pauses].slice(0, 200), speaking_seconds: m.speaking_seconds + result.speaking_seconds,
                   confidence: (m.confidence * m.weight + result.confidence * Math.max(result.speaking_seconds, 0.1)) / weight, weight }
        })
      } catch (e) {
        if (e.status === 422) return  // a cough or a breath: no words in this piece
        if (e.status === 503) { stopRecording(); setHandsFree(false); onError('Server speech recognition is unavailable; using the browser instead.'); startBrowserVoice() }
        else onError(e.message)
      } finally { setPending(n => n - 1) }
    })
  }
  const startListening = async () => {
    if (!current || liveRef.current) return
    if (!liveRecordingSupported()) { startBrowserVoice(); return }
    const questionId = current.id, questionText = current.question_text
    const onLevel = state => { setLevel(state); if (state.speaking) setHolding(false) }  // speaking again ends "still thinking"
    const recorder = new LiveRecorder({ onPiece: piece => transcribePiece(questionId, questionText, piece), onLevel })
    liveRef.current = { recorder, questionId }
    try { await recorder.start() } catch {
      liveRef.current = null; setHandsFree(false)
      onError('Microphone access was blocked. Allow it in the browser, or type your answer.'); return
    }
    if (liveRef.current?.recorder !== recorder) { recorder.stop(); return }  // moved on while the microphone was opening
    onError(''); setSpeech('Recording…')
  }
  /** Stop listening, wait for the last pieces, and return the answer and its voice measurements. */
  const finishListening = async () => {
    const live = liveRef.current
    liveRef.current = null
    setLevel(null)
    if (!live) return null
    setSpeech('Transcribing…')
    const measured = await live.recorder.stop()
    await chainRef.current
    // Speaking time spans the whole answer, as for one recording: the silences between pieces count too.
    const between = measured.gaps.reduce((sum, gap) => sum + gap, 0)
    addMeta(live.questionId, m => ({ ...m, pauses: [...m.pauses, ...measured.gaps].slice(0, 200), speaking_seconds: m.speaking_seconds + between,
                                     volume_db: measured.volumeDb, pitch_variation: measured.pitchVariation }))
    setSpeech('')
    return { text: draftsRef.current[live.questionId] || '', meta: metaRef.current[live.questionId], questionId: live.questionId }
  }
  const startVoice = () => {
    if (speech === 'Recording…') { finishListening(); return }
    if (speech) return
    startListening()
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
  // ``onDone`` runs when the question has been read out (or should have been: some browsers never fire onend).
  const askQuestion = (onDone = null, onStart = null) => {
    if (!current) return
    if (!window.speechSynthesis) { onError('Text-to-speech is not available in this browser.'); onDone?.(); return }
    window.speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(current.question_text)
    const voice = voiceFor(current.panelist); if (voice) utterance.voice = voice
    if (onDone) {
      let done = false
      const finish = () => { if (!done) { done = true; clearTimeout(timer); onDone() } }
      const timer = setTimeout(finish, (current.question_text.split(/\s+/).length / 2.2 + 3) * 1000)
      utterance.onend = finish; utterance.onerror = finish
    }
    if (onStart) utterance.onstart = onStart
    window.speechSynthesis.speak(utterance)
  }
  // Hands-free: each new question is read out, then the microphone opens; after a few seconds of silence the
  // answer is submitted and the next question (or a cross-question) follows. The candidate can still type or edit.
  const toggleHandsFree = () => { const on = !handsFree; setHandsFree(on); localStorage.setItem(HANDS_FREE_KEY, on ? '1' : '0'); if (!on) { window.speechSynthesis?.cancel(); stopRecording(); setSpeech('') } }
  const currentId = current?.id
  const handsFreeOn = canHandsFree && handsFree && !paused && !waiting && Boolean(current) && !current?.response
  useEffect(() => {
    if (!handsFreeOn) return undefined
    let cancelled = false
    autoSubmitting.current = false
    askQuestion(() => { if (!cancelled) { setSpeech(''); startListening() } }, () => { if (!cancelled) setSpeech('Reading the question…') })
    return () => { cancelled = true; window.speechSynthesis?.cancel(); stopRecording(); setSpeech('') }
  }, [handsFreeOn, currentId])  // eslint-disable-line react-hooks/exhaustive-deps
  const silence = level?.heard && !level.speaking ? level.silence : 0
  const counting = handsFreeOn && !holding && !saving && silence >= COUNTDOWN_FROM
  useEffect(() => {
    if (!handsFreeOn || holding || saving || autoSubmitting.current || silence < SUBMIT_AFTER) return
    autoSubmitting.current = true
    ;(async () => {
      const spoken = await finishListening()
      const sent = spoken && spoken.text.trim().length >= 2 && await submit(spoken)
      if (!sent) { autoSubmitting.current = false; startListening() }  // nothing usable was heard, or saving failed: keep listening
    })()
  }, [silence, handsFreeOn, holding, saving])  // eslint-disable-line react-hooks/exhaustive-deps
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
  return <><PageTitle eyebrow={`${interview.role_name} · ${isPanel ? 'Panel interview' : interview.interview_type}`} title="Your interview" description="Take a breath, gather your thoughts, and answer in your own words." action={<div className="session-header-actions"><button className="button secondary" onClick={togglePause} disabled={pauseBusy}>{pauseBusy ? 'Updating…' : paused ? 'Resume' : 'Pause'}</button><button className="button quiet" onClick={onEnd}>End session</button><div className="session-clock num"><ClockCounterClockwise size={16} aria-hidden="true"/> {String(Math.floor(seconds / 60)).padStart(2, '0')}:{String(seconds % 60).padStart(2, '0')}</div></div>}/><div className="session-layout"><div className="session-main">{paused && <div className="notice">Session paused. Your submitted answers are saved. Resume when you are ready.</div>}<div className="session-progress"><div><b>{label(current)}{current.is_followup ? '' : ` of ${writing ? Math.max(mainCount, interview.planned_questions || 0) : mainCount}`}</b><span>{answered} submitted</span></div><div className="meter"><i style={{ width: `${Math.max(8, answered / Math.max(questions.length, 1) * 100)}%` }}/></div></div>{isPanel && members.length > 0 && <div className="panel-strip" aria-label="Interview panel">{members.map(m => <div key={m.key} className={`panel-seat ${!waiting && current.panelist === m.key ? 'speaking' : ''}`} aria-current={!waiting && current.panelist === m.key ? 'true' : undefined}><span className="panel-avatar" aria-hidden="true">{INITIALS[m.key] || m.title[0]}</span><small>{m.title}</small></div>)}</div>}{waiting ? <section className="panel question-panel waiting-panel"><span className="live-spinner" aria-hidden="true"/><div><h2>{isPanel ? 'The next panel member is preparing…' : 'Writing your next question…'}</h2><p className="muted">Your answer is saved. The AI is still writing the remaining questions for this interview; the next one appears here automatically.</p></div></section> : <><section className="panel question-panel"><div className="question-meta">{current.panelist_title && <span className="chip panel-chip">{current.panelist_title}</span>}<span className="chip">{current.category || interview.interview_type}</span>{current.is_followup && <span className="chip follow-chip">{followLabel}</span>}{current.topic === ASK_TOPIC && <span className="chip muted-chip">Not scored</span>}<button className="text-button" onClick={askQuestion}>🔊 Listen to question</button></div><h2>{current.question_text}</h2>{current.code_example && <pre className="code-example">{current.code_example}</pre>}{current.topic === ASK_TOPIC ? <p className="muted">Ask one or two questions you would really ask: about the work, the team, or what success looks like. Your report gives feedback on them.</p> : current.category === 'Current Affairs' && current.source_title ? <p className="muted">Based on a news report: {current.source_title.split(': ')[0]}. The link is in your report afterwards.</p> : current.topic && <p className="muted">Topic: {current.topic}</p>}</section><section className="panel answer-panel"><div className="panel-heading"><div><h2>Your answer</h2><p>Your response is saved when you submit it.</p></div>{interview.answer_mode !== 'text' && <div className="voice-controls">{canHandsFree && <label className="hands-free-toggle"><input type="checkbox" checked={handsFree} onChange={toggleHandsFree}/> Hands-free</label>}{!(handsFree && canHandsFree) && <button className="button secondary" type="button" onClick={startVoice} disabled={speech === 'Transcribing…' || paused}>{speech === 'Recording…' ? <><Stop size={16} weight="fill" aria-hidden="true"/> Stop</> : speech ? speech : <><Microphone size={16} aria-hidden="true"/> Record answer</>}</button>}</div>}</div>{(level || speech || pending > 0) && interview.answer_mode !== 'text' && <div className={`live-status ${counting ? 'counting' : ''}`} role="status" aria-live="polite"><span className="mic-meter" aria-hidden="true"><i style={{ width: `${Math.round((level?.level || 0) * 100)}%` }}/></span><span>{counting ? `Submitting in ${Math.max(1, Math.ceil(SUBMIT_AFTER - silence))} s… keep talking to continue` : speech === 'Reading the question…' ? 'Reading the question…' : level ? (level.heard ? (level.speaking ? 'Listening…' : 'Listening… (paused)') : 'Listening: start your answer whenever you are ready') : pending > 0 || speech === 'Transcribing…' ? 'Writing down your last words…' : speech}</span>{counting && <button className="text-button" type="button" onClick={() => setHolding(true)}>I'm still thinking</button>}{holding && level && <small className="muted">Take your time: the answer is sent after you speak again and pause.</small>}</div>}<textarea aria-label="Your answer" className={current.is_coding ? 'code-answer' : ''} spellCheck={!current.is_coding} value={answer} onChange={e => setAnswer(e.target.value)} rows={9} disabled={paused} placeholder="Organize your thoughts, then write your answer here…"/><div className="answer-foot"><span>{answer.trim() ? `${answer.trim().split(/\s+/).length} words` : 'Take your time'}</span><button className="button primary" onClick={() => submit()} disabled={saving || paused || answer.trim().length < 2}>{saving ? 'Saving…' : lastReady && !writing ? 'Finish interview' : 'Submit answer'}</button></div></section></>}<div className="privacy-note">Practice feedback reflects the words you submit. Automated analysis is guidance and should not be treated as a measure of your personality or character.</div></div><aside className="panel session-side"><CameraCoach allowed={cameraAllowed} trackerRef={presenceRef} paused={paused || waiting}/><h3>Session progress</h3><p className="muted">{interview.role_name} · {interview.duration_minutes} min</p><div className="question-list">{questions.map((q, i) => <div key={q.id} className={`question-progress ${i === index ? 'current' : ''} ${q.is_followup ? 'is-followup' : ''}`}><span>{q.response ? <Check size={13} weight="bold" aria-hidden="true"/> : q.is_followup ? '↳' : String(numbers[q.id]).padStart(2, '0')}</span><div><b>{label(q)}</b><small>{q.panelist_title ? `${q.panelist_title} · ` : ''}{q.response ? 'Submitted' : i === index ? 'In progress' : 'Coming up'}</small></div></div>)}{writing && <div className="question-progress writing"><span>…</span><div><b>More questions</b><small>The AI is writing them now</small></div></div>}</div>{isPanel ? <div className="session-tip"><b>Facing a panel</b><p>Each member asks in turn and may cross-question you. Stay calm, give specific facts and examples, and defend your view with reasons.</p></div> : <div className="session-tip"><b>One answer at a time</b><p>Use a clear structure and a specific example where it fits.</p></div>}</aside></div></>
}
