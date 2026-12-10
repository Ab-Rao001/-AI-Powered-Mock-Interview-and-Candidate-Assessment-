import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { request } from '../lib/api'
import { Field } from '../components/ui'

export default function AuthScreen({ onAuthenticated, error, clearError }) {
  const navigate = useNavigate()
  const [mode, setMode] = useState(() => {
    const path = window.location.pathname
    if (path === '/reset' && new URLSearchParams(window.location.search).has('token')) return 'reset'
    return path === '/signup' ? 'register' : 'login'
  })
  // Sign-in and sign-up have their own addresses, so the landing page and search results can link to them.
  const switchTo = next => {
    setMode(next); setLocalError(''); setNotice('')
    if (next === 'login' || next === 'register') navigate(next === 'login' ? '/login' : '/signup', { replace: true })
  }
  const [notice, setNotice] = useState('')
  const [form, setForm] = useState({ full_name: '', email: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const [localError, setLocalError] = useState('')
  const [security, setSecurity] = useState({ captcha_required: false, site_key: '' })
  const [captchaToken, setCaptchaToken] = useState('')
  const captchaElement = useRef(null)
  const captchaWidget = useRef(null)
  useEffect(() => { request('/auth/security-config').then(setSecurity).catch(() => {}) }, [])
  useEffect(() => {
    if (!security.captcha_required || !security.site_key || !captchaElement.current) return
    let cancelled = false
    const render = () => {
      if (cancelled || !window.turnstile || !captchaElement.current) return
      captchaWidget.current = window.turnstile.render(captchaElement.current, {
        sitekey: security.site_key,
        callback: setCaptchaToken,
        'expired-callback': () => setCaptchaToken(''),
        'error-callback': () => setCaptchaToken(''),
      })
    }
    let script = document.querySelector('script[data-turnstile]')
    if (!script) {
      script = document.createElement('script')
      script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
      script.async = true; script.defer = true; script.dataset.turnstile = 'true'
      script.addEventListener('load', render, { once: true })
      document.head.appendChild(script)
    } else if (window.turnstile) render()
    else script.addEventListener('load', render, { once: true })
    return () => {
      cancelled = true
      if (captchaWidget.current !== null && window.turnstile) window.turnstile.remove(captchaWidget.current)
      captchaWidget.current = null
    }
  }, [security.captcha_required, security.site_key, mode])
  const set = e => setForm({ ...form, [e.target.name]: e.target.value })
  const submit = async e => {
    e.preventDefault(); clearError(); setNotice(''); setLocalError('')
    if (security.captcha_required && !captchaToken) { setLocalError('Complete the security check before continuing.'); return }
    setBusy(true)
    try {
      if (mode === 'register') {
        const result = await request('/auth/register', { method: 'POST', body: JSON.stringify({ ...form, accept_terms: accepted, captcha_token: captchaToken }) })
        if (result.verification_token) {
          const verified = await request('/auth/verify-email', { method: 'POST', body: JSON.stringify({ token: result.verification_token }) })
          onAuthenticated(verified); return
        }
        setNotice('Account created. Check your inbox for the verification link, then sign in.')
      } else if (mode === 'forgot') {
        const result = await request('/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email: form.email, captcha_token: captchaToken }) })
        setNotice(result.reset_url ? `For this development setup, use the reset link: ${result.reset_url}` : result.message)
      } else if (mode === 'reset') {
        const resetToken = new URLSearchParams(window.location.search).get('token')
        await request('/auth/reset-password', { method: 'POST', body: JSON.stringify({ token: resetToken, password: form.password, captcha_token: captchaToken }) })
        setMode('login'); navigate('/login', { replace: true }); setNotice('Password updated. Sign in with your new password.')
      } else {
        const result = await request('/auth/login', { method: 'POST', body: JSON.stringify({ email: form.email, password: form.password, captcha_token: captchaToken }) })
        onAuthenticated(result)
      }
    } catch (e2) { clearError(); setNotice(''); window.dispatchEvent(new CustomEvent('auth-error', { detail: e2.message })) }
    finally {
      setBusy(false)
      if (security.captcha_required) {
        setCaptchaToken('')
        if (captchaWidget.current !== null && window.turnstile) window.turnstile.reset(captchaWidget.current)
      }
    }
  }
  useEffect(() => { const handler = e => setLocalError(e.detail); window.addEventListener('auth-error', handler); return () => window.removeEventListener('auth-error', handler) }, [])
  const title = mode === 'register' ? 'Create your account' : mode === 'forgot' || mode === 'reset' ? 'Reset your password' : 'Welcome back'
  const subtitle = {
    register: 'Practice interviews for the role you want and see exactly what to improve.',
    forgot: 'Enter your account email and we will send you a reset link.',
    reset: 'Choose a new password for your account.',
  }[mode] || 'Sign in to continue your preparation.'
  useEffect(() => { document.title = `${mode === 'register' ? 'Create your account' : mode === 'login' ? 'Sign in' : 'Reset your password'} | InterviewAI` }, [mode])
  const action = mode === 'register' ? 'Create account' : mode === 'forgot' ? 'Send reset link' : mode === 'reset' ? 'Update password' : 'Sign in'
  return <div className="auth-layout">
    <section className="auth-promo">
      <a className="brand" href="/" onClick={e => { e.preventDefault(); navigate('/') }}><span className="brand-mark">I</span><span>Interview<span className="brand-light">AI</span></span></a>
      <div className="promo-copy">
        <div className="eyebrow">Mock interviews for Pakistan</div>
        <h1>Make practice your advantage.</h1>
        <p>For CSS, PMS, FPSC and PPSC panels and for jobs in tech and business, one answer at a time.</p>
        <ul className="promo-points">
          <li><span>01</span>Panel practice: Pakistan Affairs, current affairs, situational judgement</li>
          <li><span>02</span>Job interviews: technical, behavioural and coding</li>
          <li><span>03</span>Feedback you can act on, and progress saved as you grow</li>
        </ul>
      </div>
      <div className="promo-foot">Built for candidates preparing across Pakistan.</div>
    </section>
    <section className="auth-panel">
      <div className="auth-card">
        <div className="eyebrow">Candidate account</div>
        <h2>{title}</h2>
        <p className="auth-sub">{subtitle}</p>
        {(error || localError) && <div className="alert" role="alert">{error || localError}</div>}
        {notice && <div className="notice" role="status">{notice}</div>}
        <form onSubmit={submit}>
          {mode === 'register' && <Field label="Full name"><input name="full_name" required minLength="2" autoComplete="name" value={form.full_name} onChange={set} placeholder="Your name" /></Field>}
          <Field label="Email address"><input type="email" name="email" required autoComplete="email" value={form.email} onChange={set} placeholder="you@example.com" /></Field>
          {mode !== 'forgot' && <Field label="Password"><input type="password" name="password" required minLength="8" autoComplete={mode === 'register' || mode === 'reset' ? 'new-password' : 'current-password'} value={form.password} onChange={set} placeholder="At least 8 characters" /></Field>}
          {mode === 'register' && <label className="terms-check"><input type="checkbox" required checked={accepted} onChange={e => setAccepted(e.target.checked)} /><span>I agree to the <a href="/terms" target="_blank" rel="noreferrer">Terms of Service</a> and the <a href="/privacy" target="_blank" rel="noreferrer">Privacy Policy</a>.</span></label>}
          {security.captcha_required && <div className="captcha-wrap"><div ref={captchaElement} /><small>Protected by Cloudflare Turnstile.</small></div>}
          <button className="button primary full" disabled={busy || (mode === 'reset' && !new URLSearchParams(window.location.search).get('token'))}>{busy ? 'Please wait…' : action} <span aria-hidden="true">→</span></button>
        </form>
        <div className="auth-switch">
          {mode === 'login'
            ? <><button type="button" onClick={() => switchTo('forgot')}>Forgot password?</button><span>New here? <button type="button" onClick={() => switchTo('register')}>Create an account</button></span></>
            : mode === 'register'
              ? <span>Already have an account? <button type="button" onClick={() => switchTo('login')}>Sign in</button></span>
              : <button type="button" onClick={() => switchTo('login')}>← Back to sign in</button>}
        </div>
        <div className="auth-legal"><a href="/privacy">Privacy Policy</a><span aria-hidden="true">·</span><a href="/terms">Terms of Service</a></div>
      </div>
    </section>
  </div>
}
