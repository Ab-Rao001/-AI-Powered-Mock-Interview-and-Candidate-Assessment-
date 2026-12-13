import { useEffect, useState } from 'react'
import { request } from '../lib/api'
import { Check } from './icons'

/** Polls GET /progress/{id} while a slow request runs and shows each step, the model working on it, and timings. */
export default function LiveProgress({ progressId, title }) {
  const [state, setState] = useState(null)
  const [started] = useState(() => Date.now())
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    let live = true
    const poll = async () => {
      try { const out = await request(`/progress/${progressId}`); if (live) setState(out) } catch { /* not started yet */ }
    }
    const timer = setInterval(() => { setNow(Date.now()); poll() }, 1000)
    poll()
    return () => { live = false; clearInterval(timer) }
  }, [progressId])

  const elapsed = Math.round((now - started) / 1000)
  const steps = state?.steps || []
  return <div className="live-progress-backdrop" role="dialog" aria-modal="true" aria-labelledby="live-progress-title">
    <div className="live-progress-card" aria-live="polite">
      <div className="live-progress-head"><span className="live-spinner" aria-hidden="true"/><div><h2 id="live-progress-title">{title}</h2><p>{elapsed}s elapsed · the AI models run on this server, so this can take a minute or two.</p></div></div>
      <ol className="live-steps">
        {steps.length ? steps.map((step, index) => <li key={index} className={`live-step ${step.status}`}>
          <span className="live-step-mark" aria-hidden="true">{step.status === 'done' ? <Check size={13} weight="bold"/> : step.status === 'failed' ? '!' : ''}</span>
          <span className="live-step-text"><b>{step.label}</b>{step.model && <small>{step.model}</small>}</span>
          <span className="live-step-time">{step.seconds.toFixed(step.seconds < 10 ? 1 : 0)}s</span>
        </li>) : <li className="live-step running"><span className="live-step-mark" aria-hidden="true"/><span className="live-step-text"><b>Starting…</b></span></li>}
      </ol>
      <div className="live-progress-bar"><i style={{ width: `${Math.min(95, 8 + steps.filter(s => s.status === 'done').length * 18)}%` }}/></div>
    </div>
  </div>
}
