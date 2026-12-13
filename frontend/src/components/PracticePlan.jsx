import { useEffect, useState } from 'react'
import { request } from '../lib/api'

/** The candidate's practice plan: weekly goal, streak, retry queue (spaced repetition) and the recommended next session. */
export default function PracticePlan({ refreshKey, onRetry, onStartRecommended, busy }) {
  const [plan, setPlan] = useState(null)
  useEffect(() => {
    let live = true
    request('/practice-plan').then(out => { if (live) setPlan(out) }).catch(() => {})
    return () => { live = false }
  }, [refreshKey])
  if (!plan) return null
  const goal = Math.min(100, (plan.this_week / plan.weekly_goal) * 100)
  const rec = plan.recommendation
  return <section className="panel plan-panel">
    <div className="panel-heading"><div><h2>Your practice plan</h2><p>Built from your own scored answers. Weak answers come back until you master them.</p></div></div>
    <div className="plan-grid">
      <div className="plan-goal">
        <div className="plan-ring" role="img" aria-label={`${plan.this_week} of ${plan.weekly_goal} sessions this week`} style={{ '--goal': `${goal * 3.6}deg` }}><b>{plan.this_week}</b><small>of {plan.weekly_goal}</small></div>
        <div><b>{plan.this_week} session{plan.this_week === 1 ? '' : 's'} this week</b><small className="plan-streak">{plan.streak_days ? `${plan.streak_days}-day streak` : 'No streak yet'}</small><small>{plan.this_week >= plan.weekly_goal ? 'Weekly goal reached. Well done.' : `${plan.weekly_goal - plan.this_week} more session${plan.weekly_goal - plan.this_week === 1 ? '' : 's'} to reach this week’s goal.`}</small></div>
      </div>
      <div className="plan-next">
        <b>Recommended next session</b>
        {rec ? <><p>{rec.role_name} · {rec.interview_type} · {rec.difficulty}</p><small>{rec.reason}</small><button className="button primary" disabled={busy} onClick={() => onStartRecommended(rec)}>Start this session</button></> : <small>Complete an interview and a recommendation will appear here.</small>}
      </div>
    </div>
    <div className="plan-queue">
      <div className="plan-queue-head"><b>Answers to practise again ({plan.retry_count})</b>{plan.retry_count > 0 && <button className="button secondary" disabled={busy} onClick={() => onRetry([])}>Practise the top {Math.min(5, plan.retry_count)}</button>}</div>
      {plan.retry_queue.length ? plan.retry_queue.slice(0, 5).map(item => <div className="plan-item" key={item.question_id}>
        <div><b>{item.question}</b><small>{[item.topic, item.role].filter(Boolean).join(' · ')} · {item.attempts > 1 ? `${item.attempts} attempts, ${item.first_score}% → ${item.latest_score}%` : `scored ${item.latest_score}%`} · {item.days_ago === 0 ? 'today' : `${item.days_ago} day${item.days_ago === 1 ? '' : 's'} ago`}</small></div>
        <button className="text-button" disabled={busy} onClick={() => onRetry([item.question_id])}>Retry</button>
      </div>) : <p className="muted">{plan.improvements.length ? 'Nothing to retry right now: every weak answer has been mastered.' : `Answers that score below ${plan.thresholds.weak}% will appear here.`}</p>}
    </div>
    {plan.improvements.length > 0 && <div className="plan-wins"><b>Improved on retry</b>{plan.improvements.slice(0, 3).map(item => <div className="plan-win" key={item.question}><span>{item.question}</span><b>{item.from}% → {item.to}%</b></div>)}</div>}
  </section>
}
