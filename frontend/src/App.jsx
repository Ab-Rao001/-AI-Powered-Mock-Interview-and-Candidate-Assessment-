import { useCallback, useEffect, useRef, useState } from 'react'
import './App.css'

const API = '/api'
const readToken = () => localStorage.getItem('interviewai.token') || ''
const request = async (path, options = {}) => {
  const headers = new Headers(options.headers || {})
  if (readToken()) headers.set('Authorization', `Bearer ${readToken()}`)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const response = await fetch(`${API}${path}`, { ...options, headers })
  const payload = response.status === 204 ? null : await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.detail || payload.message || `Request failed (${response.status})`)
  return payload
}
const fmtDate = value => value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—'
const scoreColor = score => score >= 75 ? 'good' : score >= 55 ? 'mid' : 'low'

function App() {
  const [token, setToken] = useState(readToken)
  const [user, setUser] = useState(null)
  const [page, setPage] = useState('home')
  const [toast, setToast] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [dashboard, setDashboard] = useState(null)
  const [roles, setRoles] = useState([])
  const [resumes, setResumes] = useState([])
  const [syllabi, setSyllabi] = useState([])
  const [interviews, setInterviews] = useState([])
  const [reports, setReports] = useState([])
  const [notifications, setNotifications] = useState([])
  const [activeInterview, setActiveInterview] = useState(null)
  const [activeReport, setActiveReport] = useState(null)

  const notify = message => { setToast(message); window.setTimeout(() => setToast(''), 3200) }
  const loadWorkspace = useCallback(async () => {
    setError('')
    try {
      const [me, dash, roleRows, resumeRows, syllabusRows, interviewRows, reportRows] = await Promise.all([
        request('/auth/me'), request('/dashboard'), request('/roles'), request('/resumes'), request('/syllabi'), request('/interviews'), request('/interviews/reports/list'),
      ])
      const notificationRows = await request('/notifications').catch(() => [])
      setUser(me); setDashboard(dash); setRoles(roleRows); setResumes(resumeRows); setSyllabi(syllabusRows); setInterviews(interviewRows); setReports(reportRows); setNotifications(notificationRows)
    } catch (e) {
      if (e.message.includes('Sign in') || e.message.includes('expired') || e.message.includes('Account not found')) {
        localStorage.removeItem('interviewai.token'); setToken(''); setUser(null)
      } else setError(e.message)
    }
  }, [])
  useEffect(() => { if (token) loadWorkspace() }, [token, loadWorkspace])
  useEffect(() => {
    const root = document.documentElement
    const theme = user?.theme || 'auto'
    if (theme !== 'auto') { root.dataset.theme = theme; return }
    const preference = window.matchMedia('(prefers-color-scheme: dark)')
    const applyPreference = () => { root.dataset.theme = preference.matches ? 'dark' : 'light' }
    applyPreference()
    preference.addEventListener('change', applyPreference)
    return () => preference.removeEventListener('change', applyPreference)
  }, [user?.theme])
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const verifyToken = params.get('token')
    if (verifyToken && window.location.pathname === '/verify') {
      request('/auth/verify-email', { method: 'POST', body: JSON.stringify({ token: verifyToken }) })
        .then(result => { localStorage.setItem('interviewai.token', result.access_token); setToken(result.access_token); setUser(result.user); window.history.replaceState({}, '', '/'); notify('Email verified. Welcome to InterviewAI.') })
        .catch(e => { setError(e.message); setPage('auth') })
    }
  }, [])

  const logout = () => { localStorage.removeItem('interviewai.token'); setToken(''); setUser(null); setPage('home') }
  const refresh = async () => { await loadWorkspace() }
  const openReport = async id => {
    setBusy(true); setError('')
    try { setActiveReport(await request(`/interviews/reports/${id}`)); setPage('report') }
    catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const openInterview = async id => {
    setBusy(true); setError('')
    try { const row = await request(`/interviews/${id}`); setActiveInterview(row); setPage('session') }
    catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const openNotification = async item => {
    try {
      if (!item.read) {
        await request(`/notifications/${item.id}/read`, { method: 'POST' })
        setNotifications(rows => rows.map(row => row.id === item.id ? { ...row, read: true } : row))
      }
      const reportMatch = item.link?.match(/^\/reports\/([^/]+)$/)
      if (reportMatch) await openReport(reportMatch[1])
      else if (item.link?.startsWith('/resume')) setPage('resume')
      else if (item.link?.startsWith('/history')) setPage('history')
      else if (item.link?.startsWith('/study')) setPage('study')
      else setPage('home')
    } catch (e) { setError(e.message) }
  }
  const downloadReport = async id => {
    try {
      const response = await fetch(`${API}/interviews/reports/${id}/pdf`, { headers: { Authorization: `Bearer ${readToken()}` } })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(payload.detail || `Download failed (${response.status})`)
      }
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url; link.download = `interviewai-report-${id}.pdf`; link.click()
      URL.revokeObjectURL(url)
    } catch (e) { setError(e.message) }
  }
  const startInterview = async config => {
    setBusy(true); setError('')
    try {
      const row = await request('/interviews', { method: 'POST', body: JSON.stringify(config) })
      setActiveInterview(row); setPage(config.start_now ? 'session' : 'history'); await refresh(); notify(config.start_now ? 'Interview started.' : 'Interview scheduled.')
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  if (!token) return <AuthScreen onAuthenticated={result => { localStorage.setItem('interviewai.token', result.access_token); setToken(result.access_token); setUser(result.user) }} error={error} clearError={() => setError('')} />

  const nav = [
    ['home', 'Overview', '⌂', 'Home'], ['practice', 'New interview', '✦', 'Practice'], ['history', 'Interview history', '◷', 'History'],
    ['resume', 'CV analyzer', '▤', 'CV'], ['study', 'Study materials', '▧', 'Study'], ['reports', 'Reports', '▥', 'Reports'], ['settings', 'Settings', '⚙', 'Settings'], ['help', 'Help & support', '?', 'Help'],
  ]
  return <div className="app-shell">
    <aside className="sidebar">
      <button className="brand" onClick={() => setPage('home')}><span className="brand-mark">I</span><span>Interview<span className="brand-light">AI</span><small>PREPARE WITH PURPOSE</small></span></button>
      <div className="side-label">WORKSPACE</div>
      <nav>{nav.map(([id, label, icon, shortLabel]) => <button key={id} aria-label={label} title={label} className={`nav-link ${page === id ? 'selected' : ''}`} onClick={() => { setPage(id); setError('') }}><span className="nav-icon">{icon}</span><span className="nav-label-desktop">{label}</span><span className="nav-label-mobile">{shortLabel}</span>{id === 'reports' && reports.length > 0 && <b>{reports.length}</b>}</button>)}</nav>
      <div className="side-note"><div className="side-note-icon">✦</div><b>Small steps, stronger interviews.</b><p>Your practice history stays here so you can see your progress.</p></div>
      <button className="profile-button" onClick={() => setPage('settings')}><span className="avatar">{(user?.full_name || 'U').split(' ').map(x => x[0]).slice(0, 2).join('').toUpperCase()}</span><span className="profile-name">{user?.full_name || 'Candidate'}<small>{user?.email}</small></span><span className="more">•••</span></button>
    </aside>
    <div className="main-column">
      <header className="topbar"><div className="crumb">Candidate workspace <span>/</span> <b>{nav.find(x => x[0] === page)?.[1] || (page === 'session' ? 'Interview session' : page === 'report' ? 'Performance report' : 'Workspace')}</b></div><div className="top-actions"><span className="secure-label">● Your private workspace</span><NotificationCenter rows={notifications} onSelect={openNotification}/><button className="button quiet" onClick={logout}>Sign out</button></div></header>
      <main className="content">
        {error && <div role="alert" className="alert"><span>{error}</span><button onClick={() => setError('')}>×</button></div>}
        {busy && <div className="busy-line"><i /> Working…</div>}
        {page === 'home' && <HomePage user={user} data={dashboard} onNavigate={setPage} onStart={() => setPage('practice')} onReport={openReport} onInterview={openInterview} />}
        {page === 'practice' && <PracticePage user={user} roles={roles} resumes={resumes} syllabi={syllabi} onStart={startInterview} busy={busy} />}
        {page === 'session' && activeInterview && <SessionPage interview={activeInterview} onChange={setActiveInterview} onEnd={async () => { if (!window.confirm('End this interview now? Submitted answers will be assessed and saved.')) return; setBusy(true); try { const out = await request(`/interviews/${activeInterview.id}/cancel`, { method: 'POST' }); await refresh(); if (out.report_id) await openReport(out.report_id); else setPage('history') } catch (e) { setError(e.message) } finally { setBusy(false) } }} onComplete={async () => { setBusy(true); try { const out = await request(`/interviews/${activeInterview.id}/complete`, { method: 'POST' }); await refresh(); await openReport(out.report_id) } catch (e) { setError(e.message) } finally { setBusy(false) } }} onError={setError} />}
        {page === 'history' && <HistoryPage rows={interviews} onOpen={openInterview} onReport={openReport} onNew={() => setPage('practice')} onReschedule={async (id, scheduledAt) => { try { await request(`/interviews/${id}/schedule`, { method: 'PATCH', body: JSON.stringify({ scheduled_at: scheduledAt }) }); await refresh(); notify('Interview rescheduled.') } catch (e) { setError(e.message) } }} onCancel={async id => { if (!window.confirm('Cancel this scheduled interview?')) return; try { await request(`/interviews/${id}/cancel`, { method: 'POST' }); await refresh(); notify('Interview cancelled.') } catch (e) { setError(e.message) } }} />}
        {page === 'resume' && <ResumePage resumes={resumes} roles={roles} onRefresh={refresh} onError={setError} notify={notify} />}
        {page === 'study' && <StudyPage syllabi={syllabi} onRefresh={refresh} onError={setError} notify={notify} />}
        {page === 'reports' && <ReportsPage reports={reports} onOpen={openReport} />}
        {page === 'report' && activeReport && <ReportPage report={activeReport} onBack={() => setPage('reports')} onDownload={() => downloadReport(activeReport.id)} />}
        {page === 'help' && <HelpPage user={user} notify={notify} onError={setError} onNavigate={setPage} />}
        {page === 'settings' && user && <SettingsPage user={user} roles={roles} onSaved={async u => { setUser(u); notify('Settings saved.') }} onDeleted={logout} notify={notify} onError={setError} />}
      </main>
      <footer className="footer">InterviewAI <span>·</span> Practice insights describe your submitted answers and observable delivery cues; they are not a hiring decision or a measure of personality.</footer>
    </div>
    {toast && <div className="toast" role="status">✓ &nbsp;{toast}</div>}
  </div>
}

function NotificationCenter({ rows, onSelect }) {
  const unread = rows.filter(item => !item.read).length
  return <details className="notification-center">
    <summary aria-label={`${unread} unread notifications`} title="Notifications"><span aria-hidden="true">♧</span>{unread > 0 && <b>{unread > 9 ? '9+' : unread}</b>}</summary>
    <section className="notification-menu" aria-label="Notifications">
      <div className="notification-heading"><div><h2>Notifications</h2><p>{unread ? `${unread} unread` : 'You’re all caught up.'}</p></div></div>
      {rows.length ? <div className="notification-list">{rows.map(item => <button key={item.id} className={`notification-item ${item.read ? '' : 'unread'}`} onClick={event => { event.currentTarget.closest('details').open = false; onSelect(item) }}><span className="notification-dot"/><span className="notification-copy"><b>{item.message}</b><small>{fmtDate(item.created_at)}</small></span></button>)}</div> : <Empty icon="♧" title="No notifications" text="Interview reminders and report updates will appear here."/>}
    </section>
  </details>
}

function AuthScreen({ onAuthenticated, error, clearError }) {
  const [mode, setMode] = useState(() => window.location.pathname === '/reset' && new URLSearchParams(window.location.search).has('token') ? 'reset' : 'login')
  const [notice, setNotice] = useState('')
  const [form, setForm] = useState({ full_name: '', email: '', password: '' })
  const [busy, setBusy] = useState(false)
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
        const result = await request('/auth/register', { method: 'POST', body: JSON.stringify({ ...form, captcha_token: captchaToken }) })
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
        setMode('login'); window.history.replaceState({}, '', '/'); setNotice('Password updated. Sign in with your new password.')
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
  return <div className="auth-layout"><section className="auth-promo"><div className="brand promo-brand"><span className="brand-mark">I</span><span>Interview<span className="brand-light">AI</span></span></div><div className="promo-copy"><div className="eyebrow">YOUR NEXT CHAPTER STARTS HERE</div><h1>Make practice<br />your advantage.</h1><p>A thoughtful space to prepare for the interview you want, one answer at a time.</p><div className="promo-points"><div><span>01</span> Questions shaped around your role</div><div><span>02</span> Feedback you can act on</div><div><span>03</span> Progress saved as you grow</div></div></div><div className="promo-foot">Built for candidates preparing across Pakistan.</div></section><section className="auth-panel"><div className="auth-card"><div className="eyebrow">CANDIDATE ACCOUNT</div><h2>{mode === 'register' ? 'Create your account' : mode === 'forgot' || mode === 'reset' ? 'Reset your password' : 'Welcome back'}</h2><p className="muted">{mode === 'register' ? 'Start building confidence with practice that fits your goals.' : mode === 'reset' ? 'Choose a new password for your account.' : 'Sign in to continue your preparation.'}</p>{(error || localError) && <div className="alert">{error || localError}</div>}{notice && <div className="notice">{notice}</div>}<form onSubmit={submit}>
    {mode === 'register' && <Field label="Full name"><input name="full_name" required minLength="2" autoComplete="name" value={form.full_name} onChange={set} placeholder="Your name" /></Field>}
    <Field label="Email address"><input type="email" name="email" required autoComplete="email" value={form.email} onChange={set} placeholder="you@example.com" /></Field>
    {mode !== 'forgot' && <Field label="Password"><input type="password" name="password" required minLength="8" autoComplete={mode === 'register' || mode === 'reset' ? 'new-password' : 'current-password'} value={form.password} onChange={set} placeholder="At least 8 characters" /></Field>}
    {security.captcha_required && <div className="captcha-wrap"><div ref={captchaElement}/><small>Protected by Cloudflare Turnstile.</small></div>}
    <button className="button primary full" disabled={busy || (mode === 'reset' && !new URLSearchParams(window.location.search).get('token'))}>{busy ? 'Please wait…' : mode === 'register' ? 'Create account' : mode === 'forgot' ? 'Send reset link' : mode === 'reset' ? 'Update password' : 'Sign in'} <span>→</span></button></form>
    <div className="auth-switch">{mode === 'login' ? <><button onClick={() => { setMode('forgot'); setLocalError('') }}>Forgot password?</button><span>New here? <button onClick={() => { setMode('register'); setLocalError('') }}>Create account</button></span></> : <button onClick={() => { setMode('login'); setLocalError('') }}>← Back to sign in</button>}</div>
  </div></section></div>
}

function Field({ label, children, hint }) { return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label> }
function PageTitle({ eyebrow, title, description, action }) { return <div className="page-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</div> }
function Empty({ icon = '✦', title, text, action }) { return <div className="empty"><span>{icon}</span><h3>{title}</h3><p>{text}</p>{action}</div> }

function HomePage({ user, data, onNavigate, onStart, onReport, onInterview }) {
  if (!data) return <div className="loading-card">Loading your workspace…</div>
  const readiness = [data.resume_ready, data.completed > 0, data.upcoming?.length > 0].filter(Boolean).length
  return <>
    <section className="welcome-banner"><div className="welcome-copy"><div className="eyebrow light">YOUR PRACTICE SPACE</div><h1>Good to see you, {user?.full_name?.split(' ')[0] || 'there'}.</h1><p>Every practice session is a chance to get a little more prepared.</p><button className="button white" onClick={onStart}>Start a practice interview <span>→</span></button></div><div className="banner-art" aria-hidden="true"><div className="orbit orbit-a"/><div className="orbit orbit-b"/><div className="art-card"><div className="art-top"><i/> <i/> <i/></div><div className="art-lines"><b/><b/><b/><b/></div><div className="art-score">{data.average_score ?? '—'}<small>AVG. SCORE</small></div></div><span className="spark spark-one">✳</span><span className="spark spark-two">✦</span></div></section>
    <div className="stats-grid"><Stat label="Practice sessions" value={data.total} caption={`${data.completed} completed`} icon="◷"/><Stat label="Average score" value={data.average_score == null ? '—' : `${data.average_score}%`} caption={data.delta == null ? 'Your starting point' : `${data.delta >= 0 ? '+' : ''}${data.delta}% over time`} icon="↗"/><Stat label="Latest result" value={data.latest_score == null ? '—' : `${data.latest_score}%`} caption="From completed practice" icon="✧"/><Stat label="Preparation checklist" value={`${readiness}/3`} caption="Profile, practice, schedule" icon="✓"/></div>
    <div className="dashboard-grid"><section className="panel progress-panel"><div className="panel-heading"><div><h2>Your preparation</h2><p>Build a steady practice routine, at your pace.</p></div><button className="text-button" onClick={() => onNavigate('settings')}>View profile →</button></div><div className="check-list"><CheckRow done={!!data.resume_ready} title="Add your CV" detail={data.resume_ready ? 'Your latest CV is ready for role matching.' : 'Get feedback tailored to a target role.'} onClick={() => onNavigate('resume')}/><CheckRow done={data.completed > 0} title="Complete a practice session" detail={data.completed > 0 ? `${data.completed} completed session${data.completed === 1 ? '' : 's'} so far.` : 'Try a short interview and get your first report.'} onClick={onStart}/><CheckRow done={!!data.upcoming?.length} title="Plan a session" detail={data.upcoming?.length ? 'Your next session is on the calendar.' : 'Schedule a session to keep momentum.'} onClick={() => onNavigate('practice')}/></div></section><section className="panel focus-panel"><div className="panel-heading"><div><h2>Focus areas</h2><p>Based on your completed answers.</p></div><span className="small-icon">◎</span></div>{data.focus?.length ? data.focus.map(item => <div className="focus-row" key={item.name}><div className="focus-label"><span>{item.name}</span><b>{item.score}%</b></div><div className="meter"><i style={{ width: `${item.score}%` }}/></div></div>) : <Empty icon="◎" title="Your insights will appear here" text="Complete an interview to see which skills to build next."/>}</section></div>
    <div className="dashboard-grid trend-grid"><section className="panel trend-panel"><div className="panel-heading"><div><h2>Score trend</h2><p>Your completed interview scores over time.</p></div><span className="small-icon">↗</span></div><TrendChart trend={data.trend || []}/></section><section className="panel upcoming-panel"><div className="panel-heading"><div><h2>Upcoming sessions</h2><p>Appointments you’ve scheduled.</p></div><button className="text-button" onClick={() => onNavigate('history')}>View all →</button></div>{data.upcoming?.length ? data.upcoming.slice(0, 4).map(item => <div className="upcoming-row" key={item.id}><span className="upcoming-icon">◷</span><div><b>{item.role_name}</b><small>{item.interview_type} · {fmtDate(item.scheduled_at)}</small></div><button className="text-button" onClick={() => onInterview(item.id)}>Open →</button></div>) : <Empty icon="◷" title="Nothing scheduled yet" text="Choose a time for your next practice session." action={<button className="button secondary" onClick={() => onNavigate('practice')}>Schedule interview</button>}/>}</section></div>
    <section className="panel recent-panel"><div className="panel-heading"><div><h2>Recent activity</h2><p>Your latest interview sessions.</p></div><button className="text-button" onClick={() => onNavigate('history')}>View history →</button></div>{data.recent?.length ? <div className="table-wrap"><table><thead><tr><th>ROLE</th><th>INTERVIEW TYPE</th><th>DATE</th><th>STATUS</th><th>SCORE</th><th/></tr></thead><tbody>{data.recent.map(row => <tr key={row.id}><td><b>{row.role_name}</b></td><td>{row.interview_type}</td><td>{fmtDate(row.when)}</td><td><span className={`status ${row.status === 'Ready' ? 'status-ready' : ''}`}>{row.status}</span></td><td>{row.score == null ? '—' : <b className={scoreColor(row.score)}>{row.score}%</b>}</td><td>{row.report_id ? <button className="text-button" onClick={() => onReport(row.report_id)}>Report ↗</button> : <button className="text-button" onClick={() => onInterview(row.id)}>Open →</button>}</td></tr>)}</tbody></table></div> : <Empty title="Your first session starts here" text="When you complete an interview, your activity will show up here." action={<button className="button secondary" onClick={onStart}>Set up an interview →</button>}/>}</section>
  </>
}
function Stat({ label, value, caption, icon }) { return <div className="stat-card"><div className="stat-icon">{icon}</div><div className="stat-label">{label}</div><div className="stat-value">{value}</div><div className="stat-caption">{caption}</div></div> }
function CheckRow({ done, title, detail, onClick }) { return <button className="check-row" onClick={onClick}><span className={`check-mark ${done ? 'checked' : ''}`}>{done ? '✓' : '○'}</span><span className="check-copy"><b>{title}</b><small>{detail}</small></span><span className="chevron">→</span></button> }
function TrendChart({ trend }) {
  const values = trend.slice(-8)
  if (!values.length) return <Empty icon="↗" title="Your score trend starts with your first report" text="Complete an interview to track results over time." />
  const points = values.map((item, index) => ({
    x: values.length === 1 ? 50 : 8 + index * (84 / (values.length - 1)),
    y: 92 - Math.max(0, Math.min(100, item.score)) * 0.82,
    ...item,
  }))
  return <div className="chart-wrap"><svg role="img" aria-label="Completed interview score trend" viewBox="0 0 100 100" preserveAspectRatio="none"><title>Interview score trend</title>{[10, 35, 60, 85].map(y => <line key={y} x1="5" x2="95" y1={y} y2={y} className="chart-gridline"/>)}<polyline points={points.map(point => `${point.x},${point.y}`).join(' ')} className="chart-line"/>{points.map((point, i) => <g key={`${point.label}-${i}`}><circle cx={point.x} cy={point.y} r="2.1" className="chart-point"><title>{point.label}: {point.score}%</title></circle></g>)}</svg><div className="chart-labels"><span>{values[0].label || 'Earlier'}</span><b>{values.at(-1).score}% latest</b><span>{values.at(-1).label || 'Latest'}</span></div></div>
}

function PracticePage({ user, roles, resumes, syllabi, onStart, busy }) {
  const [config, setConfig] = useState({ job_role_id: user?.target_role_id || '', interview_type: user?.preferred_category === 'government' ? 'Government' : 'Technical', difficulty: 'Intermediate', duration_minutes: 15, answer_mode: 'text', coding_language: 'JavaScript', question_source: 'mixed', resume_id: '', syllabus_id: '', selected_topics: [], scheduled_at: '', start_now: true })
  const [step, setStep] = useState(1)
  const [group, setGroup] = useState('technical')
  const [schedule, setSchedule] = useState(false)
  const [research, setResearch] = useState(null)
  const [researchBusy, setResearchBusy] = useState(false)
  const filteredRoles = roles.filter(r => r.category === group)
  const selectedRole = roles.find(r => r.id === config.job_role_id)
  const topics = syllabi.find(s => s.id === config.syllabus_id)?.topics || []
  const set = (key, value) => setConfig(c => ({ ...c, [key]: value }))
  const generateResearch = async () => { if (!config.job_role_id) return; setResearchBusy(true); try { const result = await request(`/roles/${config.job_role_id}/research`, { method: 'POST' }); setResearch(result); } catch (e) { window.alert(e.message) } finally { setResearchBusy(false) } }
  const submit = e => {
    e.preventDefault()
    onStart({ ...config, duration_minutes: Number(config.duration_minutes), coding_language: config.coding_language, scheduled_at: schedule && config.scheduled_at ? new Date(config.scheduled_at).toISOString() : null, start_now: !schedule })
  }
  return <><PageTitle eyebrow="MAKE IT YOURS" title="Set up your interview" description="Choose what you want to practice. You can start now or put a session on your calendar."/><form className="setup-layout" onSubmit={submit}><div className="setup-main"><div className="step-indicator"><span className={step >= 1 ? 'active' : ''}>01</span><i/><span className={step >= 2 ? 'active' : ''}>02</span><i/><span className={step >= 3 ? 'active' : ''}>03</span><div><b>{step === 1 ? 'Choose a role' : step === 2 ? 'Shape your session' : 'Ready when you are'}</b><small>Step {step} of 3</small></div></div>
    {step === 1 && <section className="panel setup-panel"><div className="panel-heading"><div><h2>What role are you preparing for?</h2><p>Select a career path to tailor questions and feedback.</p></div></div><div className="segmented"><button type="button" className={group === 'technical' ? 'active' : ''} onClick={() => { setGroup('technical'); set('job_role_id', '') }}>Technical roles</button><button type="button" className={group === 'government' ? 'active' : ''} onClick={() => { setGroup('government'); set('job_role_id', '') }}>Government roles</button></div><div className="role-grid">{filteredRoles.map(role => <button type="button" className={`role-card ${config.job_role_id === role.id ? 'chosen' : ''}`} key={role.id} onClick={() => set('job_role_id', role.id)}><span className="role-icon">{role.category === 'technical' ? '⌘' : '✧'}</span><b>{role.role_name}</b><small>{role.description}</small><span className="select-dot">{config.job_role_id === role.id ? '✓' : '+'}</span></button>)}</div>{!filteredRoles.length && <Empty title="No roles available" text="The role list has not been loaded."/>}<div className="setup-footer"><span>Questions adapt to your selected role.</span><button type="button" className="button primary" disabled={!config.job_role_id} onClick={() => setStep(2)}>Continue <span>→</span></button></div></section>}
    {step === 2 && <section className="panel setup-panel"><h2>Shape your session</h2><p className="panel-sub">Pick the interview style, challenge level, and question sources.</p><div className="field-grid"><Field label="Interview category"><select value={config.interview_type} onChange={e => set('interview_type', e.target.value)}>{(selectedRole?.category === 'government' ? ['Government', 'Role knowledge', 'Behavioral', 'Mixed'] : ['Technical', 'Behavioral', 'Mixed', 'Coding challenge', 'System design', 'HR / General']).map(t => <option key={t}>{t}</option>)}</select></Field><Field label="Difficulty"><select value={config.difficulty} onChange={e => set('difficulty', e.target.value)}>{['Beginner', 'Intermediate', 'Advanced'].map(t => <option key={t}>{t}</option>)}</select></Field><Field label="Duration"><select value={config.duration_minutes} onChange={e => set('duration_minutes', e.target.value)}>{[15, 25, 40].map(n => <option value={n} key={n}>{n} minutes</option>)}</select></Field><Field label="Answer mode"><select value={config.answer_mode} onChange={e => set('answer_mode', e.target.value)}><option value="text">Typed answers</option><option value="voice" disabled={!user?.consent_audio}>Voice (transcription)</option><option value="video" disabled>Voice + camera (not available yet)</option></select></Field></div>{(config.interview_type === 'Coding challenge' || selectedRole?.coding_role) && <Field label="Coding language"><select value={config.coding_language} onChange={e => set('coding_language', e.target.value)}>{['JavaScript', 'Python', 'Java', 'C++'].map(language => <option key={language}>{language}</option>)}</select></Field>}<Field label="Question source"><select value={config.question_source} onChange={e => set('question_source', e.target.value)}><option value="mixed">Role + study material</option><option value="role">Role-based</option><option value="syllabus" disabled={!syllabi.length}>My study material</option></select></Field>{config.question_source !== 'role' && <Field label="Study material"><select value={config.syllabus_id} onChange={e => { set('syllabus_id', e.target.value); set('selected_topics', []) }}><option value="">{syllabi.length ? 'Choose an uploaded document' : 'Upload study material first'}</option>{syllabi.map(s => <option value={s.id} key={s.id}>{s.title}</option>)}</select></Field>}{topics.length > 0 && <Field label="Topics to focus on"><div className="topic-list">{topics.map(t => <label key={t} className="topic-check"><input type="checkbox" checked={config.selected_topics.includes(t)} onChange={e => set('selected_topics', e.target.checked ? [...config.selected_topics, t] : config.selected_topics.filter(x => x !== t))}/>{t}</label>)}</div></Field>}{resumes.length > 0 && <Field label="CV context (optional)"><select value={config.resume_id} onChange={e => set('resume_id', e.target.value)}><option value="">Don't include a CV</option>{resumes.map(r => <option value={r.id} key={r.id}>{r.file_name}</option>)}</select></Field>}<div className="research-box"><div><b>Role research</b><small>Review available references. Technical roles may retrieve a Wikipedia summary; government briefs are curated, not live current-affairs updates.</small>{research?.sources?.length > 0 && <small className="research-count">{research.sources.length} reference{research.sources.length === 1 ? '' : 's'} ready</small>}</div><button type="button" className="button secondary" disabled={researchBusy || !config.job_role_id} onClick={generateResearch}>{researchBusy ? 'Finding sources…' : 'Find role sources'}</button></div><div className="setup-footer"><button type="button" className="button quiet" onClick={() => setStep(1)}>← Back</button><button type="button" className="button primary" onClick={() => setStep(3)}>Review session <span>→</span></button></div></section>}
    {step === 3 && <section className="panel setup-panel"><h2>Ready to practice?</h2><p className="panel-sub">Review your choices and choose when you’d like to begin.</p><div className="review-card"><ReviewRow label="Role" value={selectedRole?.role_name}/><ReviewRow label="Interview" value={`${config.interview_type} · ${config.difficulty}`}/><ReviewRow label="Duration" value={`${config.duration_minutes} minutes · ${config.answer_mode === 'text' ? 'Typed answers' : config.answer_mode}`}/><ReviewRow label="Question source" value={config.question_source === 'syllabus' ? 'Study material' : config.question_source === 'role' ? 'Role research' : 'Role + study material'}/></div>{config.answer_mode === 'voice' && <MicrophoneCheck/>}<div className="segmented schedule-toggle"><button type="button" className={!schedule ? 'active' : ''} onClick={() => setSchedule(false)}>Start now</button><button type="button" className={schedule ? 'active' : ''} onClick={() => setSchedule(true)}>Schedule for later</button></div>{schedule && <Field label="Date and time"><input required type="datetime-local" min={new Date(Date.now() + 60000).toISOString().slice(0, 16)} value={config.scheduled_at} onChange={e => set('scheduled_at', e.target.value)}/></Field>}<div className="privacy-note">Voice transcription uses your browser’s speech recognition. A microphone check only tests access; it does not record or upload audio. Camera analysis is not available yet.</div><div className="setup-footer"><button type="button" className="button quiet" onClick={() => setStep(2)}>← Edit choices</button><button className="button primary" disabled={busy || (schedule && !config.scheduled_at)}>{busy ? 'Preparing…' : schedule ? 'Schedule interview →' : 'Begin interview →'}</button></div></section>}
  </div><aside className="setup-aside"><div className="aside-illustration">✦</div><h3>A practice session that fits you.</h3><p>Your role, level, and study topics help shape a focused set of questions.</p><div className="aside-divider"/><b>Good to know</b><ul><li>Each question is saved when you submit it.</li><li>You can end a session at any time.</li><li>Your report separates answer scores from delivery cues.</li></ul></aside></form></>
}
function ReviewRow({ label, value }) { return <div className="review-row"><span>{label}</span><b>{value || '—'}</b></div> }

function MicrophoneCheck() {
  const [status, setStatus] = useState('')
  const [checking, setChecking] = useState(false)
  const check = async () => {
    if (!navigator.mediaDevices?.getUserMedia) { setStatus('Microphone access is unavailable in this browser. You can still type answers.'); return }
    setChecking(true); setStatus('')
    let stream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      setStatus('Microphone access is ready. Nothing was recorded or uploaded.')
    } catch (error) {
      setStatus(error.name === 'NotAllowedError' ? 'Microphone permission was denied. You can still type answers.' : 'No microphone is available. You can still type answers.')
    } finally {
      stream?.getTracks().forEach(track => track.stop())
      setChecking(false)
    }
  }
  return <div className="microphone-check"><div><b>Before you begin</b><small>Test browser access to your microphone. This check never records audio.</small>{status && <small className="mic-status" role="status">{status}</small>}</div><button type="button" className="button secondary" disabled={checking} onClick={check}>{checking ? 'Checking…' : 'Test microphone'}</button></div>
}

function SessionPage({ interview, onChange, onEnd, onComplete, onError }) {
  const questions = interview.questions || []
  const [index, setIndex] = useState(() => Math.max(0, questions.findIndex(question => !question.response)))
  const [answer, setAnswer] = useState('')
  const [seconds, setSeconds] = useState(0)
  const [saving, setSaving] = useState(false)
  const [paused, setPaused] = useState(interview.raw_status === 'paused')
  const [pauseBusy, setPauseBusy] = useState(false)
  const [speech, setSpeech] = useState('')
  const current = questions[index]
  useEffect(() => { if (paused) return undefined; const t = setInterval(() => setSeconds(s => s + 1), 1000); return () => clearInterval(t) }, [paused])
  useEffect(() => { setAnswer(current?.response?.answer_text || ''); setSpeech('') }, [current?.id])
  const submit = async () => {
    if (!current || answer.trim().length < 2) { onError('Write at least a short answer before continuing.'); return }
    setSaving(true); onError('')
    try {
      const result = await request(`/interviews/${interview.id}/answers`, { method: 'POST', body: JSON.stringify({ question_id: current.id, answer_text: answer.trim(), answer_mode: interview.answer_mode, duration_seconds: seconds }) })
      let nextQuestions = [...questions]
      nextQuestions[index] = { ...current, response: { ...(current.response || {}), answer_text: answer.trim() } }
      if (result.follow_up) nextQuestions.splice(index + 1, 0, result.follow_up)
      const next = { ...interview, questions: nextQuestions, answered_count: (interview.answered_count || 0) + (current.response ? 0 : 1) }
      onChange(next)
      if (result.follow_up) { setIndex(index + 1); setSeconds(0) }
      else if (index < nextQuestions.length - 1) { setIndex(index + 1); setSeconds(0) }
      else { onComplete() }
    } catch (e) { onError(e.message) } finally { setSaving(false) }
  }
  const startVoice = () => {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!Recognition) { onError('Speech recognition is not supported by this browser. You can type your answer instead.'); return }
    const recognition = new Recognition(); recognition.lang = 'en-US'; recognition.interimResults = true
    recognition.onresult = event => { const transcript = Array.from(event.results).map(result => result[0].transcript).join(''); setAnswer(transcript) }
    recognition.onerror = event => onError(`Microphone transcription stopped: ${event.error}`)
    recognition.onend = () => setSpeech('')
    recognition.start(); setSpeech('Listening…')
  }
  const askQuestion = () => { if (!current) return; if (!window.speechSynthesis) { onError('Text-to-speech is not available in this browser.'); return } window.speechSynthesis.cancel(); window.speechSynthesis.speak(new SpeechSynthesisUtterance(current.question_text)) }
  const togglePause = async () => {
    setPauseBusy(true); onError('')
    try { const updated = await request(`/interviews/${interview.id}/${paused ? 'start' : 'pause'}`, { method: 'POST' }); onChange(updated); setPaused(!paused) }
    catch (e) { onError(e.message) } finally { setPauseBusy(false) }
  }
  if (!current) return <div className="panel"><Empty title="No questions are available" text="Return to setup and create a new session."/></div>
  const answered = questions.filter(q => q.response).length
  return <><PageTitle eyebrow={`${interview.role_name} · ${interview.interview_type}`} title="Your interview" description="Take a breath, gather your thoughts, and answer in your own words." action={<div className="session-header-actions"><button className="button secondary" onClick={togglePause} disabled={pauseBusy}>{pauseBusy ? 'Updating…' : paused ? 'Resume' : 'Pause'}</button><button className="button quiet" onClick={onEnd}>End session</button><div className="session-clock">◷ &nbsp;{String(Math.floor(seconds / 60)).padStart(2, '0')}:{String(seconds % 60).padStart(2, '0')}</div></div>}/><div className="session-layout"><div className="session-main">{paused && <div className="notice">Session paused. Your submitted answers are saved. Resume when you are ready.</div>}<div className="session-progress"><div><b>Question {index + 1}</b><span>{answered} submitted</span></div><div className="meter"><i style={{ width: `${Math.max(8, answered / Math.max(questions.length, 1) * 100)}%` }}/></div></div><section className="panel question-panel"><div className="question-meta"><span className="chip">{current.category || interview.interview_type}</span>{current.is_followup && <span className="chip follow-chip">Follow-up</span>}<button className="text-button" onClick={askQuestion}>🔊 Listen to question</button></div><h2>{current.question_text}</h2>{current.code_example && <pre className="code-example">{current.code_example}</pre>}{current.topic && <p className="muted">Topic: {current.topic}</p>}</section><section className="panel answer-panel"><div className="panel-heading"><div><h2>Your answer</h2><p>Your response is saved when you submit it.</p></div>{interview.answer_mode !== 'text' && <button className="button secondary" type="button" onClick={startVoice}>🎙 {speech || 'Answer by voice'}</button>}</div><textarea aria-label="Your answer" className={current.is_coding ? 'code-answer' : ''} spellCheck={!current.is_coding} value={answer} onChange={e => setAnswer(e.target.value)} rows={9} disabled={paused} placeholder="Organize your thoughts, then write your answer here…"/><div className="answer-foot"><span>{answer.trim() ? `${answer.trim().split(/\s+/).length} words` : 'Take your time'}</span><button className="button primary" onClick={submit} disabled={saving || paused || answer.trim().length < 2}>{saving ? 'Saving…' : index === questions.length - 1 && !current.is_followup ? 'Finish interview →' : 'Submit answer →'}</button></div></section><div className="privacy-note">Practice feedback reflects the words you submit. Automated analysis is guidance and should not be treated as a measure of your personality or character.</div></div><aside className="panel session-side"><h3>Session progress</h3><p className="muted">{interview.role_name} · {interview.duration_minutes} min</p><div className="question-list">{questions.map((q, i) => <div key={q.id} className={`question-progress ${i === index ? 'current' : ''}`}><span>{q.response ? '✓' : String(i + 1).padStart(2, '0')}</span><div><b>{q.is_followup ? 'Follow-up question' : `Question ${i + 1}`}</b><small>{q.response ? 'Submitted' : i === index ? 'In progress' : 'Coming up'}</small></div></div>)}</div><div className="session-tip"><b>One answer at a time</b><p>Use a clear structure and a specific example where it fits.</p></div></aside></div></>
}

function HistoryPage({ rows, onOpen, onReport, onNew, onReschedule, onCancel }) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('all')
  const [category, setCategory] = useState('all')
  const [dates, setDates] = useState({ from: '', to: '' })
  const [rescheduleValues, setRescheduleValues] = useState({})
  const categories = [...new Set(rows.map(row => row.interview_type))].sort()
  const filtered = rows.filter(row => {
    const when = row.started_at || row.scheduled_at || ''
    return `${row.role_name} ${row.interview_type}`.toLowerCase().includes(query.toLowerCase()) &&
      (status === 'all' || row.status.toLowerCase() === status) &&
      (category === 'all' || row.interview_type === category) &&
      (!dates.from || when.slice(0, 10) >= dates.from) && (!dates.to || when.slice(0, 10) <= dates.to)
  })
  const initialReschedule = row => {
    if (rescheduleValues[row.id]) return rescheduleValues[row.id]
    if (!row.scheduled_at) return ''
    const local = new Date(new Date(row.scheduled_at).getTime() - new Date(row.scheduled_at).getTimezoneOffset() * 60000)
    return local.toISOString().slice(0, 16)
  }
  return <><PageTitle eyebrow="YOUR PRACTICE JOURNEY" title="Interview history" description="Revisit past sessions and pick up where you left off." action={<button className="button primary" onClick={onNew}>＋ New interview</button>}/><section className="panel"><div className="filters"><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search by role or type…" aria-label="Search interviews"/><select value={status} onChange={e => setStatus(e.target.value)}><option value="all">All statuses</option><option value="ready">Ready</option><option value="scheduled">Scheduled</option><option value="in progress">In progress</option><option value="paused">Paused</option><option value="incomplete">Incomplete</option></select><select aria-label="Filter by interview type" value={category} onChange={e => setCategory(e.target.value)}><option value="all">All types</option>{categories.map(type => <option key={type}>{type}</option>)}</select><input type="date" aria-label="From date" value={dates.from} onChange={e => setDates(d => ({ ...d, from: e.target.value }))}/><input type="date" aria-label="To date" value={dates.to} onChange={e => setDates(d => ({ ...d, to: e.target.value }))}/><span>{filtered.length} session{filtered.length === 1 ? '' : 's'}</span></div>{filtered.length ? <div className="table-wrap"><table><thead><tr><th>ROLE</th><th>TYPE / DIFFICULTY</th><th>DATE</th><th>PROGRESS</th><th>STATUS</th><th>RESULT / ACTIONS</th></tr></thead><tbody>{filtered.map(row => <tr key={row.id}><td><b>{row.role_name}</b></td><td>{row.interview_type}<small className="cell-sub">{row.difficulty}</small></td><td>{fmtDate(row.started_at || row.scheduled_at)}</td><td>{row.answered_count || 0}/{row.question_count || 0}</td><td><span className={`status ${row.status === 'Ready' ? 'status-ready' : ''}`}>{row.status}</span></td><td>{row.report_id ? <button className="text-button" onClick={() => onReport(row.report_id)}>View report →</button> : row.status === 'Scheduled' ? <div className="history-actions"><details><summary>Reschedule</summary><div className="reschedule-pop"><input type="datetime-local" min={new Date(Date.now() + 60000).toISOString().slice(0, 16)} value={initialReschedule(row)} onChange={e => setRescheduleValues(v => ({ ...v, [row.id]: e.target.value }))}/><button className="button secondary small-button" disabled={!initialReschedule(row)} onClick={() => initialReschedule(row) && onReschedule(row.id, new Date(initialReschedule(row)).toISOString())}>Save date</button></div></details><button className="text-button cancel-link" onClick={() => onCancel(row.id)}>Cancel</button></div> : row.status === 'In progress' || row.status === 'Paused' ? <button className="text-button" onClick={() => onOpen(row.id)}>Continue →</button> : <span className="muted">—</span>}</td></tr>)}</tbody></table></div> : <Empty title="No sessions found" text="Try another search or set up a new interview." action={<button className="button secondary" onClick={onNew}>Set up interview →</button>}/>}</section></>
}

function ResumePage({ resumes, roles, onRefresh, onError, notify }) {
  const [file, setFile] = useState(null)
  const [roleId, setRoleId] = useState('')
  const [busy, setBusy] = useState(false)
  const [analysis, setAnalysis] = useState(null)
  const upload = async e => { e.preventDefault(); if (!file) return; setBusy(true); onError(''); try { const data = new FormData(); data.append('file', file); await request('/resumes', { method: 'POST', body: data }); setFile(null); e.target.reset(); await onRefresh(); notify('CV uploaded and processed.') } catch (err) { onError(err.message) } finally { setBusy(false) } }
  const analyze = async id => { const resume = resumes.find(r => r.id === id); const target = roleId || roles.find(r => r.role_name === resume?.analysis?.role_name)?.id || roles[0]?.id; if (!target) return; setBusy(true); onError(''); try { const data = new FormData(); data.append('job_role_id', target); const out = await request(`/resumes/${id}/analyze`, { method: 'POST', body: data }); setAnalysis(out.analysis); await onRefresh(); notify('CV analysis complete.') } catch (e) { onError(e.message) } finally { setBusy(false) } }
  const remove = async id => { if (!window.confirm('Delete this CV and its saved analysis?')) return; try { await request(`/resumes/${id}`, { method: 'DELETE' }); await onRefresh(); notify('CV deleted.') } catch (e) { onError(e.message) } }
  return <><PageTitle eyebrow="YOUR EXPERIENCE, IN CONTEXT" title="CV analyzer" description="Review how your CV aligns with a role and find clear ways to strengthen it."/><div className="resource-grid"><section className="panel"><div className="panel-heading"><div><h2>Upload a CV</h2><p>PDF or DOCX, up to 10 MB. Text based documents only.</p></div><span className="small-icon">▤</span></div><form onSubmit={upload} className="upload-form"><label className="dropzone"><input type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" required onChange={e => setFile(e.target.files?.[0] || null)}/><span className="upload-icon">↑</span><b>{file?.name || 'Choose a CV to upload'}</b><small>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB` : 'Click to browse · PDF or DOCX'}</small></label><button className="button primary full" disabled={busy || !file}>{busy ? 'Processing…' : 'Upload CV'}</button></form></section><section className="panel"><div className="panel-heading"><div><h2>Match to a role</h2><p>Compare your experience with role requirements.</p></div><span className="small-icon">◎</span></div><Field label="Target role"><select value={roleId} onChange={e => setRoleId(e.target.value)}><option value="">Choose a role</option>{roles.map(r => <option value={r.id} key={r.id}>{r.role_name}</option>)}</select></Field><p className="help-copy">Your latest CV is used for the role match. The analysis reviews the document content and role requirements.</p></section></div><section className="panel resource-list"><div className="panel-heading"><div><h2>Your CV versions</h2><p>{resumes.length} uploaded document{resumes.length === 1 ? '' : 's'}</p></div></div>{resumes.length ? resumes.map(r => <div className="resource-row" key={r.id}><span className="file-icon">PDF</span><div className="resource-info"><b>{r.file_name}</b><small>Uploaded {fmtDate(r.uploaded_at)} · {r.status}</small></div><span className={`status ${r.is_active ? 'status-ready' : ''}`}>{r.is_active ? 'Current' : 'Previous version'}</span><button className="button secondary small-button" disabled={busy || !roleId} onClick={() => analyze(r.id)}>Analyze</button><button className="icon-button danger" title="Delete CV" onClick={() => remove(r.id)}>×</button></div>) : <Empty title="No CV uploaded yet" text="Upload a PDF or DOCX to see role specific feedback."/>}</section>{analysis && <AnalysisCard analysis={analysis}/>}</>
}
function AnalysisCard({ analysis }) { return <section className="panel analysis-panel"><div className="panel-heading"><div><div className="eyebrow">ROLE MATCH</div><h2>{analysis.role_name} · {analysis.match_score}%</h2></div><span className="score-ring">{analysis.match_score}</span></div><div className="analysis-columns">{[['Strengths', analysis.strengths], ['Areas to improve', analysis.improvement_areas], ['Skills to highlight', analysis.missing_skills], ['Suggestions', analysis.suggestions]].map(([title, list]) => <div key={title}><h3>{title}</h3><ul>{(list || []).map((item, i) => <li key={i}>{typeof item === 'string' ? item : item.text || JSON.stringify(item)}</li>)}</ul></div>)}</div></section> }

function StudyPage({ syllabi, onRefresh, onError, notify }) {
  const [file, setFile] = useState(null); const [title, setTitle] = useState(''); const [busy, setBusy] = useState(false)
  const upload = async e => { e.preventDefault(); if (!file) return; setBusy(true); onError(''); try { const data = new FormData(); data.append('file', file); data.append('title', title); await request('/syllabi', { method: 'POST', body: data }); setFile(null); setTitle(''); e.target.reset(); await onRefresh(); notify('Study material processed.') } catch (err) { onError(err.message) } finally { setBusy(false) } }
  const remove = async id => { if (!window.confirm('Delete this study material?')) return; try { await request(`/syllabi/${id}`, { method: 'DELETE' }); await onRefresh(); notify('Study material deleted.') } catch (e) { onError(e.message) } }
  return <><PageTitle eyebrow="LEARN FROM YOUR MATERIAL" title="Study materials" description="Turn your own syllabus and notes into focused interview questions."/><section className="panel"><div className="panel-heading"><div><h2>Add a document</h2><p>Supported formats: PDF, DOCX, and TXT · Maximum 10 MB.</p></div></div><form className="study-upload" onSubmit={upload}><Field label="Document title"><input value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. Database Systems syllabus" maxLength={255}/></Field><label className="file-picker"><input type="file" required accept=".pdf,.docx,.txt,application/pdf,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={e => setFile(e.target.files?.[0] || null)}/><span>{file?.name || 'Choose PDF, DOCX, or TXT'}</span><b>Browse</b></label><button className="button primary" disabled={busy || !file}>{busy ? 'Processing…' : 'Upload material'}</button></form></section><section className="panel resource-list"><div className="panel-heading"><div><h2>Uploaded material</h2><p>{syllabi.length} document{syllabi.length === 1 ? '' : 's'} available for question generation.</p></div></div>{syllabi.length ? syllabi.map(doc => <div className="syllabus-card" key={doc.id}><div className="resource-row"><span className="file-icon study-icon">TXT</span><div className="resource-info"><b>{doc.title}</b><small>{doc.file_name} · Uploaded {fmtDate(doc.uploaded_at)}</small></div><span className="status status-ready">{doc.status}</span><button className="icon-button danger" title="Delete material" onClick={() => remove(doc.id)}>×</button></div><div className="topic-list material-topics">{doc.topics?.map(topic => <span className="chip" key={topic}>{topic}</span>)}</div></div>) : <Empty title="No study material yet" text="Upload a document with headings so InterviewAI can identify topics."/>}</section></>
}

function ReportsPage({ reports, onOpen }) { return <><PageTitle eyebrow="REFLECT AND IMPROVE" title="Your reports" description="Review the feedback and recommendations from completed interviews."/><section className="panel">{reports.length ? <div className="report-grid">{reports.map(r => <button className="report-card" key={r.id} onClick={() => onOpen(r.id)}><div className="report-card-top"><span className="report-icon">✧</span><span className={`score-pill ${scoreColor(r.overall_score)}`}>{r.overall_score}%</span></div><h3>{r.role || 'Interview report'}</h3><p>{r.interview_type}</p><div className="report-card-foot"><span>{fmtDate(r.generated_at)}</span><b>View report →</b></div></button>)}</div> : <Empty icon="▥" title="Your reports will live here" text="Complete a practice interview to receive your first performance report."/>}</section></> }

function ReportPage({ report, onBack, onDownload }) {
  const content = report
  return <><PageTitle eyebrow="YOUR PRACTICE REFLECTION" title="Interview report" description={`${content.role || 'Interview'} · ${content.interview_type || ''}`} action={<button className="button secondary" onClick={onBack}>← All reports</button>}/><section className="report-hero panel"><div><div className="eyebrow">OVERALL PRACTICE SCORE</div><div className={`report-score ${scoreColor(content.overall_score)}`}>{content.overall_score}<small>/100</small></div><p>{content.feedback || 'Review the individual criteria below to see where to focus next.'}</p></div><div className="report-actions"><button className="button primary" onClick={onDownload}>Download PDF ↓</button><span>{fmtDate(content.completed_at)}</span></div></section><div className="report-detail-grid"><section className="panel"><div className="panel-heading"><div><h2>Answer criteria</h2><p>Scores based on your submitted answers.</p></div></div>{(content.details || []).map(d => <div className="criterion" key={d.criterion}><div className="focus-label"><b>{d.criterion}</b><span>{d.score}%</span></div><div className="meter"><i style={{ width: `${d.score}%` }}/></div><p>{d.comments}</p></div>)}</section><section className="panel"><div className="panel-heading"><div><h2>Recommendations</h2><p>Practical ideas for your next session.</p></div></div>{(content.recommendations || []).map((r, i) => <div className="recommendation" key={`${r.title}-${i}`}><span>{String(i + 1).padStart(2, '0')}</span><div><b>{r.title}</b><p>{r.detail}</p></div></div>)}{!content.recommendations?.length && <p className="muted">No recommendations were added to this report.</p>}</section></div><section className="panel delivery-panel"><div className="panel-heading"><div><h2>Delivery observations</h2><p>Reported separately from answer content.</p></div></div><div className="delivery-grid">{[['Confidence cue', content.confidence_level], ['Nervousness cue', content.nervousness_level], ['Engagement cue', content.engagement_level]].map(([label, value]) => <div key={label}><span>{label}</span><b>{value == null ? 'Not assessed' : `${Math.round(value)}%`}</b></div>)}</div><div className="privacy-note">{content.delivery_note || content.disclaimer || 'Delivery indicators describe observable practice cues only. They do not measure a candidate’s true emotional state, personality, or character.'}</div></section><section className="panel answer-review"><div className="panel-heading"><div><h2>Answer review</h2><p>Questions and your responses from this session.</p></div></div>{(content.answers || []).map((a, i) => <details key={`${a.question}-${i}`}><summary>{a.question}<span>{a.relevance == null ? '' : ` · ${a.relevance}% relevance`}</span></summary><p><b>Your answer:</b> {a.answer}</p>{a.comments && <p><b>Feedback:</b> {a.comments}</p>}{a.speech && <p><b>Speech notes:</b> {a.speech.pace_feedback} {a.speech.clarity_feedback} {a.speech.filler_word_observations}</p>}{a.source_url && <p><b>Reference:</b> <a href={a.source_url} target="_blank" rel="noreferrer">{a.source_title || 'View source'} ↗</a></p>}</details>)}</section></>
}

function SettingsPage({ user, roles, onSaved, onDeleted, notify, onError }) {
  const [data, setData] = useState({ ...user }); const [busy, setBusy] = useState(false)
  const [passwords, setPasswords] = useState({ current_password: '', new_password: '' })
  const [passwordBusy, setPasswordBusy] = useState(false)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const set = (key, value) => setData(current => ({ ...current, [key]: value }))
  const save = async e => { e.preventDefault(); setBusy(true); onError(''); try { const result = await request('/profile', { method: 'PATCH', body: JSON.stringify(data) }); onSaved(result) } catch (err) { onError(err.message) } finally { setBusy(false) } }
  const exportData = async () => { try { const result = await request('/profile/export'); const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'interviewai-data-export.json'; a.click(); URL.revokeObjectURL(url) } catch (e) { onError(e.message) } }
  const changePassword = async () => { setPasswordBusy(true); onError(''); try { await request('/profile/password', { method: 'POST', body: JSON.stringify(passwords) }); setPasswords({ current_password: '', new_password: '' }); notify('Password updated.') } catch (e) { onError(e.message) } finally { setPasswordBusy(false) } }
  const deleteAccount = async () => { if (!window.confirm('Permanently delete your account, uploaded documents, interview history, and reports? This cannot be undone.')) return; setDeleteBusy(true); onError(''); try { await request('/profile', { method: 'DELETE' }); onDeleted() } catch (e) { onError(e.message); setDeleteBusy(false) } }
  return <><PageTitle eyebrow="ACCOUNT AND PRIVACY" title="Settings" description="Manage your profile, preferences, and optional practice features."/><form className="settings-layout" onSubmit={save}><section className="panel settings-panel"><div className="panel-heading"><div><h2>Your profile</h2><p>Help us personalize your interview preparation.</p></div></div><div className="field-grid"><Field label="Full name"><input required minLength="2" maxLength="150" value={data.full_name || ''} onChange={e => set('full_name', e.target.value)}/></Field><Field label="Email address"><input disabled value={data.email || ''}/></Field><Field label="Education"><input value={data.education || ''} onChange={e => set('education', e.target.value)} placeholder="e.g. BS Computer Science"/></Field><Field label="Field of study"><input value={data.field_of_study || ''} onChange={e => set('field_of_study', e.target.value)} placeholder="e.g. Software Engineering"/></Field><Field label="Experience level"><select value={data.experience_level || ''} onChange={e => set('experience_level', e.target.value)}><option value="">Choose</option>{['Student', 'Fresh graduate', 'Entry level', 'Experienced'].map(x => <option key={x}>{x}</option>)}</select></Field><Field label="Target role"><select value={data.target_role_id || ''} onChange={e => set('target_role_id', e.target.value)}><option value="">Choose a role</option>{roles.map(r => <option key={r.id} value={r.id}>{r.role_name}</option>)}</select></Field></div><Field label="Professional summary"><textarea rows={3} value={data.professional_summary || ''} onChange={e => set('professional_summary', e.target.value)} placeholder="A short summary of your professional background"/></Field><Field label="Professional profile links"><textarea rows={2} value={data.profile_links || ''} onChange={e => set('profile_links', e.target.value)} placeholder="Optional links you choose to share"/></Field></section><section className="panel settings-panel"><div className="panel-heading"><div><h2>Preferences & consent</h2><p>Optional features stay off unless you choose to enable them.</p></div></div><Field label="Theme"><select value={data.theme || 'auto'} onChange={e => set('theme', e.target.value)}><option value="auto">Match device</option><option value="light">Light</option><option value="dark">Dark</option></select></Field><Toggle label="Voice input" description="Allow microphone transcription during practice sessions." checked={!!data.consent_audio} onChange={v => set('consent_audio', v)}/><Toggle label="Camera features" description="Consent is stored, but camera capture and visual analysis are not implemented yet." checked={!!data.consent_video} onChange={v => set('consent_video', v)}/><Toggle label="Professional profile analysis" description="Use the professional summary and links you provide to review consistency." checked={!!data.consent_profile_analysis} onChange={v => set('consent_profile_analysis', v)}/><Toggle label="Practice reminders" description="Show reminders for upcoming sessions in the app." checked={!!data.practice_reminders} onChange={v => set('practice_reminders', v)}/><Toggle label="Email notifications" description="Receive account and report updates by email when configured." checked={!!data.notify_email} onChange={v => set('notify_email', v)}/><div className="privacy-note">Voice and camera practice require separate consent. Video is not recorded by this app. Visual confidence and emotion inference is intentionally not presented.</div><button className="button primary" disabled={busy}>{busy ? 'Saving…' : 'Save settings →'}</button></section><section className="panel settings-panel"><div className="panel-heading"><div><h2>Change password</h2><p>Use at least 8 characters for your new password.</p></div></div><Field label="Current password"><input type="password" autoComplete="current-password" value={passwords.current_password} onChange={e => setPasswords(p => ({ ...p, current_password: e.target.value }))}/></Field><Field label="New password"><input type="password" minLength="8" autoComplete="new-password" value={passwords.new_password} onChange={e => setPasswords(p => ({ ...p, new_password: e.target.value }))}/></Field><button type="button" className="button secondary" disabled={passwordBusy || !passwords.current_password || passwords.new_password.length < 8} onClick={changePassword}>{passwordBusy ? 'Updating…' : 'Update password'}</button></section><section className="panel settings-panel"><div className="panel-heading"><div><h2>Data controls</h2><p>Download a copy or permanently delete your account and uploaded data.</p></div></div><div className="row-actions"><button type="button" className="button secondary" onClick={exportData}>Export my data ↓</button><button type="button" className="button danger-button" disabled={deleteBusy} onClick={deleteAccount}>{deleteBusy ? 'Deleting…' : 'Delete my account'}</button></div></section></form></>
}
function HelpPage({ user, notify, onError, onNavigate }) {
  const [subject, setSubject] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async event => {
    event.preventDefault(); onError('')
    if (subject.trim().length < 3 || message.trim().length < 10) { onError('Add a subject and a message with at least 10 characters.'); return }
    setBusy(true)
    try {
      const result = await request('/support', { method: 'POST', body: JSON.stringify({ subject: subject.trim(), body: message.trim() }) })
      setSubject(''); setMessage(''); notify(result.message)
    } catch (error) { onError(error.message) } finally { setBusy(false) }
  }
  return <><PageTitle eyebrow="HELP AND SUPPORT" title="How can we help?" description="Find answers to common questions or save a support message to your account."/><div className="help-grid"><section className="panel support-panel"><div className="panel-heading"><div><h2>Contact support</h2><p>Your message is saved to your account with the email address shown.</p></div></div><form onSubmit={submit}><Field label="Your email"><input type="email" readOnly value={user.email}/></Field><Field label="Subject"><input required minLength="3" maxLength="200" value={subject} onChange={event => setSubject(event.target.value)} placeholder="What do you need help with?"/></Field><Field label="Message"><textarea required minLength="10" maxLength="4000" rows={6} value={message} onChange={event => setMessage(event.target.value)} placeholder="Describe the issue or question…"/></Field><button className="button primary" disabled={busy}>{busy ? 'Saving…' : 'Save message →'}</button></form></section><section className="panel faq-panel"><div className="panel-heading"><div><h2>Quick answers</h2><p>What to expect from the current website.</p></div></div><details><summary>Which documents can I upload?</summary><p>CVs support PDF and DOCX. Study materials support PDF, DOCX, and TXT. Scanned image-only documents are not processed.</p></details><details><summary>Does voice mode record me?</summary><p>Voice input uses browser speech recognition to fill your answer. The microphone pre-check only verifies access; it does not save audio.</p></details><details><summary>Does the score decide whether I’m hireable?</summary><p>No. Scores are practice feedback about the answers you submitted, not a hiring decision or a measure of personality.</p></details><details><summary>Can I use video or camera analysis?</summary><p>Not yet. Camera capture and visual analysis are not available in this website.</p></details><button type="button" className="button secondary" onClick={() => onNavigate('settings')}>Review privacy and consent settings →</button></section></div></>
}
function Toggle({ label, description, checked, onChange }) { return <label className="toggle-row"><span><b>{label}</b><small>{description}</small></span><input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)}/><i/></label> }

export default App
