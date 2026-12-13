import { fmtDate, scoreColor } from '../lib/api'
import { PageTitle } from '../components/ui'
import { levelLabel } from '../lib/levels'
import { DownloadSimple, TrendUp, TrendDown, ArrowClockwise } from '../components/icons'

const METHOD_NAMES = { model: 'Trained model', ai: 'AI rubric', rules: 'Rule-based estimate' }
const methodLabel = m => {
  const used = Object.keys(METHOD_NAMES).filter(k => m[k])
  if (used.length > 1) return 'Mixed scoring'
  return METHOD_NAMES[used[0] || m.primary] || METHOD_NAMES.rules
}

export default function ReportPage({ report, onBack, onDownload, onRetry, busy }) {
  const content = report
  const method = content.scoring_method
  return <>
    <PageTitle eyebrow="YOUR PRACTICE REFLECTION" title="Interview report" description={`${content.role || 'Interview'} · ${content.interview_type || ''}${content.difficulty ? ` · ${content.difficulty}` : ''}${content.experience_level ? ` · ${levelLabel(content.experience_level)}` : ''}`} action={<button className="button secondary" onClick={onBack}>All reports</button>}/>
    <section className="report-hero panel">
      <div>
        <div className="eyebrow">OVERALL PRACTICE SCORE{content.overall_band ? ` · ${content.overall_band.toUpperCase()}` : ''}</div>
        <div className={`report-score ${scoreColor(content.overall_score)}`}>{content.overall_score}<small>/100</small></div>
        {content.summary?.status === 'pending' && <p className="muted">A short written summary is being prepared by the local language model…</p>}{content.summary?.text && <p className="report-summary">{content.summary.text} <small className="muted">(written by {content.summary.model?.replace('ollama:', '')} from your scores)</small></p>}<p>{content.feedback || 'Review the individual criteria below to see where to focus next.'}</p>
        {method && <p className="method-note" role="note"><span className={`chip ${method.rules ? 'muted-chip' : ''}`}>{methodLabel(method)}</span> {method.label}</p>}
      </div>
      <div className="report-actions"><button className="button primary" onClick={onDownload}><DownloadSimple size={16} aria-hidden="true"/> Download PDF</button><span>{fmtDate(content.completed_at)}</span>{content.answered != null && <span>{content.answered} answered{content.unanswered ? ` · ${content.unanswered} skipped` : ''}</span>}</div>
    </section>
    <div className="report-detail-grid">
      <section className="panel"><div className="panel-heading"><div><h2>Assessment criteria</h2><p>Averaged across your submitted answers.</p></div></div>
        {(content.details || []).map(d => <div className="criterion" key={d.criterion}><div className="focus-label"><b>{d.criterion}</b><span>{d.score}%</span></div><div className="meter" role="img" aria-label={`${d.criterion} ${d.score} percent`}><i style={{ width: `${d.score}%` }}/></div><p>{d.comments}</p></div>)}
      </section>
      <section className="panel"><div className="panel-heading"><div><h2>Strengths and next steps</h2><p>What went well, and what to practise next.</p></div></div>
        {content.strengths?.length > 0 && <p><b>Strengths:</b> {content.strengths.join(', ')}</p>}
        {content.improvements?.length > 0 && <ul className="improvement-list">{content.improvements.map(item => <li key={item.criterion}><b>{item.criterion}:</b> {item.tip}</li>)}</ul>}
        {(content.recommendations || []).map((r, i) => <div className="recommendation" key={`${r.title}-${i}`}><span>{String(i + 1).padStart(2, '0')}</span><div><b>{r.title}</b><p>{r.detail}</p></div></div>)}
        {!content.recommendations?.length && <p className="muted">No recommendations were added to this report.</p>}
      </section>
    </div>
    {content.topics?.length > 0 && <section className="panel"><div className="panel-heading"><div><h2>Topics covered</h2><p>Average answer score for each topic in this session.</p></div></div>
      {content.topics.map(t => <div className="focus-row" key={t.topic}><div className="focus-label"><span>{t.topic}</span><b>{t.score}%</b></div><div className="meter"><i style={{ width: `${t.score}%` }}/></div></div>)}
    </section>}
    {content.level_check && <section className="panel"><div className="panel-heading"><div><h2>What your level calls for</h2><p>At {content.level_check.level} level, a strong answer shows {content.level_check.expect}. Coaching from the words you used: not part of your score.</p></div></div>
      <ul className="level-checks">{content.level_check.checks.map(c => <li key={c.sign} className={c.tip ? 'rare' : 'seen'}><b>{c.sign}</b><span className="level-count">{c.answers} of {c.of} answers</span>{c.tip && <span className="level-tip">{c.tip}</span>}</li>)}</ul>
    </section>}
    {content.adaptive?.length > 0 && <section className="panel"><div className="panel-heading"><div><h2>How the interview adapted</h2><p>Later questions got harder or easier with how your answers were going, as a real interviewer would.</p></div></div>
      <ul className="improvement-list">{content.adaptive.map(line => <li key={line}>{line}</li>)}</ul>
    </section>}
    {content.candidate_questions && <section className="panel"><div className="panel-heading"><div><h2>Your questions for the interviewer</h2><p>Asking good questions is part of a real interview. Coaching only: not part of your score.</p></div></div>
      <p><b>You asked:</b> {content.candidate_questions.answer}</p>
      {content.candidate_questions.notes?.length > 0 && <ul className="improvement-list">{content.candidate_questions.notes.map(note => <li key={note}>{note}</li>)}</ul>}
    </section>}
    {content.presence && <PresenceSection presence={content.presence}/>}
    <section className="panel answer-review"><div className="panel-heading"><div><h2>Answer review</h2><p>Each question, your response, and feedback on it.</p></div></div>
      {(content.answers || []).map((a, i) => <details key={`${a.question}-${i}`}>
        <summary><span className="answer-q">{a.panelist_title && <span className="chip panel-chip">{a.panelist_title}</span>} {a.is_followup ? (a.panelist_title ? 'Cross-question: ' : 'Follow-up: ') : ''}{a.question}</span>{a.average != null ? <span className={`answer-score ${scoreColor(a.average)}`}>{a.average}%</span> : a.relevance != null ? <span className="answer-score">{a.relevance}% relevance</span> : null}</summary>
        {a.previous && <div className={`attempt-compare ${a.average >= a.previous.average ? 'up' : 'down'}`}><b>{a.average >= a.previous.average ? <TrendUp size={15} aria-hidden="true"/> : <TrendDown size={15} aria-hidden="true"/>} {a.previous.average}% → {a.average}%</b><span>compared with your last attempt at this question{a.previous.attempts > 1 ? ` (${a.previous.attempts + 1} attempts in total)` : ''}</span><details><summary>Show your previous answer</summary><p>{a.previous.answer}</p></details></div>}
        <p><b>Your answer:</b> {a.answer}</p>
        {a.scores && <div className="score-chips">{Object.entries(a.scores).map(([name, value]) => <span className="chip" key={name}>{name} {value}</span>)}<span className="chip muted-chip">{METHOD_NAMES[a.method] || METHOD_NAMES.rules}</span></div>}
        {a.comments && <p><b>Feedback:</b> {a.comments}</p>}
        {a.rewrite && <p><b>A stronger answer could:</b> {a.rewrite}</p>}
        {a.level_tip && <p><b>At your level ({content.experience_level}):</b> {a.level_tip}</p>}
        {a.low_confidence && <p className="muted">The voice transcript had low confidence, so this score may not reflect what you said.</p>}
        {a.speech && <p><b>Speech notes:</b> {a.speech.pace_feedback} {a.speech.clarity_feedback} {a.speech.filler_word_observations} {a.speech.pause_observations && !a.speech.pause_observations.startsWith('Pause timing needs') ? a.speech.pause_observations : ''}</p>}
        {a.speech?.voice_feedback && <p><b>Voice:</b> {a.speech.voice_feedback}</p>}
        {a.presence?.length > 0 && <p><b>On camera:</b> {a.presence.join(' ')}</p>}
        {a.question_id && !a.is_followup && a.average != null && a.average < 70 && onRetry && <p><button className="button secondary small-button" disabled={busy} onClick={() => onRetry(a.question_id)}><ArrowClockwise size={15} aria-hidden="true"/> Practise this question again</button></p>}
        {a.source_url ? <p><b>Reference:</b> <a href={a.source_url} target="_blank" rel="noreferrer noopener">{a.source_title || 'View source'}</a></p> : a.source_title && <p><b>Based on:</b> {a.source_title}</p>}
      </details>)}
    </section>
    {content.rubric?.length > 0 && <section className="panel"><div className="panel-heading"><div><h2>How answers are assessed</h2><p>Each answer is scored 0–100 on these criteria. 85+ excellent, 70+ good, 50+ developing.</p></div></div><ul className="improvement-list">{content.rubric.map(c => <li key={c.criterion}><b>{c.criterion}:</b> {c.description}</li>)}</ul></section>}
    <div className="privacy-note">{content.disclaimer || 'Practice feedback describes your submitted answers. It is not a hiring decision or a measure of personality or character.'}</div>
  </>
}

const pct = value => value == null ? null : Math.round(value * 100)

/** Camera coaching: what the camera saw, kept apart from the score (backend/app/services/presence.py). */
function PresenceSection({ presence }) {
  const tiles = [
    ['Facing the camera', pct(presence.eye_contact)],
    ['Sitting upright', pct(presence.upright)],
    ['In the frame', pct(presence.face_visible)],
    ['Hands moving (when in view)', pct(presence.gesturing)],
  ].filter(([, value]) => value != null)
  return <section className="panel"><div className="panel-heading"><div><h2>Delivery &amp; presence</h2><p>What the camera saw during {presence.answers} answer{presence.answers === 1 ? '' : 's'}. Coaching only: it is not part of your score.</p></div></div>
    {tiles.map(([name, value]) => <div className="focus-row" key={name}><div className="focus-label"><span>{name}</span><b>{value}%</b></div><div className="meter"><i style={{ width: `${value}%` }}/></div></div>)}
    {presence.face_touches > 0 && <p className="muted">Face touches: {presence.face_touches}</p>}
    {presence.feedback?.length > 0 && <ul className="improvement-list">{presence.feedback.map(tip => <li key={tip}>{tip}</li>)}</ul>}
    <p className="muted">Measured in your browser; no video was recorded or sent. Expressions such as smiling describe your face, not your feelings.</p>
  </section>
}
