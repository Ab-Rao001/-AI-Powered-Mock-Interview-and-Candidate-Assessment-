import { useEffect, useRef, useState } from 'react'
import { cameraSupported, PresenceTracker } from '../lib/presence'

const CAMERA_KEY = 'interviewai.camera'

/** What the camera check says about the picture right now; an empty list means ready. */
const problems = live => {
  if (live.face === 'none') return ['Move so your face is in view.']
  const out = []
  if (live.face === 'many') out.push('Only you should be in view.')
  if (live.brightness != null && live.brightness < 0.22) out.push('Add light in front of you: your face is dark.')
  if (live.brightness != null && live.brightness > 0.85) out.push('The picture is very bright: move away from a window behind the camera.')
  if (live.size && live.size < 0.12) out.push('Sit a little closer to the camera.')
  if (live.size > 0.6) out.push('Sit a little further back, so your shoulders are in view.')
  if (!live.centered) out.push('Centre yourself in the picture.')
  return out
}

/**
 * Camera coaching, opt-in per device and only with camera consent in Settings. The webcam is read in this browser
 * (lib/presence.js) and never recorded or sent; each answer carries a few numbers. ``trackerRef`` gets the running
 * tracker once the camera check is done, so the session can measure each answer.
 */
export default function CameraCoach({ allowed, trackerRef, paused }) {
  const supported = cameraSupported()
  const [on, setOn] = useState(() => allowed && supported && localStorage.getItem(CAMERA_KEY) === '1')
  const [stage, setStage] = useState(on ? 'loading' : 'off')   // off, loading, check, calibrating, ready, failed
  const [live, setLive] = useState(null)
  const [message, setMessage] = useState('')
  const video = useRef(null)
  const tracker = useRef(null)

  useEffect(() => {
    if (!on) return undefined
    let cancelled = false
    const t = new PresenceTracker(state => { if (!cancelled) setLive(state) })
    tracker.current = t
    t.start(video.current)
      .then(() => { if (!cancelled) setStage('check') })
      .catch(error => {
        if (cancelled) return
        setStage('failed')
        setMessage(error?.name === 'NotAllowedError' ? 'The camera is blocked. Allow it for this site in your browser, then turn coaching on again.'
          : error?.name === 'NotFoundError' ? 'No camera was found.' : 'The camera could not start on this device.')
      })
    return () => { cancelled = true; t.stop(); tracker.current = null; trackerRef.current = null; setLive(null) }
  }, [on, trackerRef])

  useEffect(() => { tracker.current?.setPaused(paused) }, [paused, stage])

  const toggle = () => {
    const next = !on
    setOn(next); setStage(next ? 'loading' : 'off'); setMessage('')
    localStorage.setItem(CAMERA_KEY, next ? '1' : '0')
  }
  const calibrate = async () => {
    setStage('calibrating')
    await tracker.current?.calibrate(2)
    if (!tracker.current) return
    tracker.current.beginSegment()
    trackerRef.current = tracker.current
    setStage('ready')
  }

  if (!allowed) return <div className="camera-coach"><b>Camera coaching</b><p className="muted">Turn on <i>Camera features</i> in Settings to get feedback on eye contact, posture and gestures. Video stays on your device.</p></div>
  if (!supported) return null
  const issues = live ? problems(live) : []
  return <div className="camera-coach">
    <label className="hands-free-toggle"><input type="checkbox" checked={on} onChange={toggle}/> Camera coaching</label>
    {!on && <p className="muted">Feedback on eye contact, posture and gestures. The video stays in your browser and is never recorded.</p>}
    <video ref={video} className={`self-view ${on && stage !== 'failed' ? '' : 'hidden'}`} muted playsInline aria-label="Your camera preview"/>
    {on && stage === 'loading' && <p className="muted" role="status">Starting the camera…</p>}
    {on && (stage === 'check' || stage === 'calibrating') && <div className="camera-check" role="status">
      {!live ? <p>Looking for your face…</p> : issues.length ? <ul>{issues.map(text => <li key={text}>{text}</li>)}</ul> : <p>Lighting and framing look good.</p>}
      {stage === 'calibrating' ? <p><b>Keep looking at the camera lens…</b></p>
        : <button type="button" className="button secondary" disabled={live?.face !== 'one'} onClick={calibrate}>Look at the lens, then press here</button>}
    </div>}
    {on && stage === 'ready' && <p className="muted camera-live" role="status">{issues.length && live?.face !== 'one' ? issues[0] : 'Coaching on: shown in your report, not in your score.'}</p>}
    {message && <p className="camera-error" role="alert">{message}</p>}
  </div>
}
