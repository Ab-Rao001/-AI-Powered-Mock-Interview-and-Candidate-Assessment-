import { useCallback, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import './App.css'
import './theme.css'
import { clearToken, downloadFile, readToken, request, saveToken } from './lib/api'
import { Empty } from './components/ui'
import NotificationCenter from './components/NotificationCenter'
import LiveProgress from './components/LiveProgress'
import AuthScreen from './pages/AuthScreen'
import LandingPage from './pages/LandingPage'
import LegalPage from './pages/LegalPage'
import TermsUpdate from './components/TermsUpdate'
import HomePage from './pages/HomePage'
import PracticePage from './pages/PracticePage'
import SessionPage from './pages/SessionPage'
import HistoryPage from './pages/HistoryPage'
import ResumePage from './pages/ResumePage'
import StudyPage from './pages/StudyPage'
import ReportsPage from './pages/ReportsPage'
import ReportPage from './pages/ReportPage'
import SettingsPage from './pages/SettingsPage'
import HelpPage from './pages/HelpPage'
import AdminPage from './pages/AdminPage'
import { BookOpenText, ChartBar, Check, ClockCounterClockwise, DownloadSimple, FileText, Gear, House, PlusCircle, Question, ShieldCheck, SignOut, X, DotsThreeOutline } from './components/icons'

// [path, sidebar label, icon, mobile label]
const NAV = [
  ['/', 'Overview', House, 'Home', true], ['/practice', 'New interview', PlusCircle, 'Practice', true], ['/history', 'History', ClockCounterClockwise, 'History', true],
  ['/resume', 'CV analyzer', FileText, 'CV', false], ['/study', 'Study material', BookOpenText, 'Study', false], ['/reports', 'Reports', ChartBar, 'Reports', true], ['/settings', 'Settings', Gear, 'Settings', false], ['/help', 'Help', Question, 'Help', false],
]
// The fifth field: shown in the phone's bottom bar. The others sit behind its More button, so the bar keeps five readable targets.
const ADMIN_NAV = ['/admin', 'Admin', ShieldCheck, 'Admin', false]
const crumbFor = pathname => pathname === '/admin' ? 'Platform admin' : pathname.startsWith('/session/') ? 'Interview session' : /^\/reports\/.+/.test(pathname) ? 'Performance report' : NAV.find(([path]) => path === pathname)?.[1] || 'Workspace'

function App() {
  const navigate = useNavigate()
  const location = useLocation()
  // A password-reset link opens signed out: the reset form is on the sign-in screen, which a signed-in browser never
  // shows (the link would land on the dashboard), and a reset ends every session anyway.
  const [token, setToken] = useState(() => {
    if (window.location.pathname === '/reset' && new URLSearchParams(window.location.search).has('token')) { clearToken(); return '' }
    return readToken()
  })
  const [user, setUser] = useState(null)
  const [toast, setToast] = useState('')
  const [moreOpen, setMoreOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [live, setLive] = useState(null)
  const [installPrompt, setInstallPrompt] = useState(null)
  useEffect(() => {
    // Chrome and Edge offer installation through this event; Safari users use Share > Add to Home Screen.
    const offer = event => { event.preventDefault(); setInstallPrompt(event) }
    const installed = () => setInstallPrompt(null)
    window.addEventListener('beforeinstallprompt', offer)
    window.addEventListener('appinstalled', installed)
    return () => { window.removeEventListener('beforeinstallprompt', offer); window.removeEventListener('appinstalled', installed) }
  }, [])
  const install = async () => { if (!installPrompt) return; installPrompt.prompt(); await installPrompt.userChoice.catch(() => null); setInstallPrompt(null) }
  // Runs a slow request while showing its live steps; work receives the progress id to send.
  const track = useCallback(async (title, work) => {
    const id = crypto.randomUUID()
    setLive({ id, title })
    try { return await work(id) } finally { setLive(null) }
  }, [])
  // Errors belong to the screen that raised them, so they disappear when the user navigates away.
  const [errorState, setErrorState] = useState(null)
  const error = errorState && errorState.path === location.pathname ? errorState.message : ''
  const setError = useCallback(message => setErrorState(message ? { message, path: window.location.pathname } : null), [])
  const [dashboard, setDashboard] = useState(null)
  const [roles, setRoles] = useState([])
  const [resumes, setResumes] = useState([])
  const [syllabi, setSyllabi] = useState([])
  const [interviews, setInterviews] = useState([])
  const [reports, setReports] = useState([])
  const [notifications, setNotifications] = useState([])

  const notify = useCallback(message => { setToast(message); window.setTimeout(() => setToast(''), 3200) }, [])
  const signOut = useCallback(() => { clearToken(); setToken(''); setUser(null) }, [])
  const signIn = useCallback(result => { saveToken(result.access_token); setToken(result.access_token); setUser(result.user) }, [])
  const loadWorkspace = useCallback(async () => {
    try {
      const [me, dash, roleRows, resumeRows, syllabusRows, interviewRows, reportRows] = await Promise.all([
        request('/auth/me'), request('/dashboard'), request('/roles'), request('/resumes'), request('/syllabi'), request('/interviews'), request('/interviews/reports/list'),
      ])
      const notificationRows = await request('/notifications').catch(() => [])
      setUser(me); setDashboard(dash); setRoles(roleRows); setResumes(resumeRows); setSyllabi(syllabusRows); setInterviews(interviewRows); setReports(reportRows); setNotifications(notificationRows)
    } catch (e) {
      if (e.status === 401) signOut()
      else setError(e.message)
    }
  }, [signOut, setError])
  // Loading from the API is an external sync; state is only set after the requests resolve.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { if (token) loadWorkspace() }, [token, loadWorkspace])
  useEffect(() => { if (token) document.title = 'InterviewAI' }, [token])  // the signed-out screens set their own
  useEffect(() => {
    if (!moreOpen) return
    const close = e => { if (e.key === 'Escape') setMoreOpen(false) }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [moreOpen])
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
    const verifyToken = new URLSearchParams(location.search).get('token')
    if (!verifyToken || location.pathname !== '/verify') return
    request('/auth/verify-email', { method: 'POST', body: JSON.stringify({ token: verifyToken }) })
      .then(result => { signIn(result); navigate('/', { replace: true }); notify('Email verified. Welcome to InterviewAI.') })
      .catch(e => { setError(e.message); navigate('/login', { replace: true }) })
  }, [location.pathname, location.search, navigate, notify, signIn, setError])

  const logout = () => { signOut(); navigate('/') }
  const refresh = loadWorkspace
  const openNotification = async item => {
    try {
      if (!item.read) {
        await request(`/notifications/${item.id}/read`, { method: 'POST' })
        setNotifications(rows => rows.map(row => row.id === item.id ? { ...row, read: true } : row))
      }
      const known = ['/reports/', '/resume', '/history', '/study']
      navigate(known.some(prefix => item.link?.startsWith(prefix)) ? item.link : '/')
    } catch (e) { setError(e.message) }
  }
  const startInterview = async config => {
    setBusy(true); setError('')
    try {
      const row = await track(config.start_now ? 'Preparing your interview' : 'Preparing your scheduled interview', progressId => request('/interviews', { method: 'POST', body: JSON.stringify(config), progressId }))
      await refresh()
      navigate(config.start_now ? `/session/${row.id}` : '/history')
      notify(config.start_now ? 'Interview started.' : 'Interview scheduled.')
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const startRetry = async questionIds => {
    setBusy(true); setError('')
    try {
      const row = await request('/interviews/retry', { method: 'POST', body: JSON.stringify({ question_ids: questionIds }) })
      await refresh()
      navigate(`/session/${row.id}`)
      notify('Retry session started. Try a fuller answer this time.')
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const startRecommended = rec => startInterview({ job_role_id: rec.job_role_id, interview_type: rec.interview_type, difficulty: rec.difficulty, duration_minutes: rec.duration_minutes, answer_mode: 'text', coding_language: 'JavaScript', question_source: 'role', selected_topics: [], start_now: true })
  const finishInterview = async (interviewId, action) => {
    setBusy(true); setError('')
    try {
      const out = await track('Scoring your answers and building your report', progressId => request(`/interviews/${interviewId}/${action}`, { method: 'POST', progressId }))
      await refresh()
      navigate(out.report_id ? `/reports/${out.report_id}` : '/history')
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  if (location.pathname === '/privacy' || location.pathname === '/terms') return <LegalPage kind={location.pathname.slice(1)} />
  // Signed out: the landing page at "/" (unless there is a message to show, such as an expired session), the sign-in
  // screen everywhere else (/login, /signup, /reset, and app addresses opened without a session).
  if (!token) return location.pathname === '/' && !error
    ? <LandingPage onNavigate={navigate} />
    : <AuthScreen onAuthenticated={signIn} error={error} clearError={() => setError('')} />

  const navItems = user?.is_admin ? [...NAV, ADMIN_NAV] : NAV
  const moreSelected = navItems.some(([path, , , , primary]) => !primary && path === location.pathname)
  const openReport = id => navigate(`/reports/${id}`)
  const openInterview = id => navigate(`/session/${id}`)
  return <div className="app-shell">
    <aside className="sidebar">
      <button className="brand" onClick={() => navigate('/')}><span className="brand-mark">IA</span><span>InterviewAI</span></button>
      <nav>{navItems.map(([path, label, Icon, shortLabel, primary]) => <button key={path} aria-label={label} title={label} aria-current={location.pathname === path ? 'page' : undefined} className={`nav-link ${location.pathname === path ? 'selected' : ''} ${primary ? '' : 'nav-secondary'}`} onClick={() => navigate(path)}><Icon className="nav-icon" size={19} weight={location.pathname === path ? 'fill' : 'regular'} aria-hidden="true"/><span className="nav-label-desktop">{label}</span><span className="nav-label-mobile">{shortLabel}</span>{path === '/reports' && reports.length > 0 && <b>{reports.length}</b>}</button>)}<button className={`nav-link nav-more ${moreSelected ? 'selected' : ''}`} aria-label="More pages" aria-haspopup="menu" aria-expanded={moreOpen} onClick={() => setMoreOpen(open => !open)}><DotsThreeOutline className="nav-icon" size={19} weight={moreSelected ? 'fill' : 'regular'} aria-hidden="true"/><span className="nav-label-mobile">More</span></button></nav>
      <button className="profile-button" onClick={() => navigate('/settings')}><span className="avatar">{(user?.full_name || 'U').split(' ').map(x => x[0]).slice(0, 2).join('').toUpperCase()}</span><span className="profile-name">{user?.full_name || 'Candidate'}<small>{user?.email}</small></span></button>
    </aside>
    <div className="main-column">
      <header className="topbar"><div className="crumb"><b>{crumbFor(location.pathname)}</b></div><div className="top-actions">{installPrompt && <button className="button secondary install-button" onClick={install} title="Install InterviewAI as an app on this device"><DownloadSimple size={16} aria-hidden="true"/> Install app</button>}<NotificationCenter rows={notifications} onSelect={openNotification}/><button className="button quiet" onClick={logout}><SignOut size={16} aria-hidden="true"/> Sign out</button></div></header>
      <main className="content">
        {error && <div role="alert" className="alert"><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={16} aria-hidden="true"/></button></div>}
        {busy && !live && <div className="busy-line" role="status"><i /> Working…</div>}
        {live && <LiveProgress key={live.id} progressId={live.id} title={live.title}/>}
        <Routes>
          <Route path="/" element={<HomePage user={user} data={dashboard} onNavigate={navigate} onStart={() => navigate('/practice')} onReport={openReport} onInterview={openInterview} onRetry={startRetry} onStartRecommended={startRecommended} busy={busy} />}/>
          <Route path="/practice" element={user ? <PracticePage user={user} roles={roles} resumes={resumes} syllabi={syllabi} onStart={startInterview} busy={busy} /> : <div className="loading-card">Loading your workspace…</div>}/>
          <Route path="/session/:id" element={<SessionRoute cameraAllowed={Boolean(user?.consent_video)} onError={setError} onEnd={id => { if (window.confirm('End this interview now? Submitted answers will be assessed and saved.')) finishInterview(id, 'cancel') }} onComplete={id => finishInterview(id, 'complete')} />}/>
          <Route path="/history" element={<HistoryPage rows={interviews} onOpen={openInterview} onReport={openReport} onNew={() => navigate('/practice')} onReschedule={async (id, scheduledAt) => { try { await request(`/interviews/${id}/schedule`, { method: 'PATCH', body: JSON.stringify({ scheduled_at: scheduledAt }) }); await refresh(); notify('Interview rescheduled.') } catch (e) { setError(e.message) } }} onCancel={async id => { if (!window.confirm('Cancel this scheduled interview?')) return; try { await request(`/interviews/${id}/cancel`, { method: 'POST' }); await refresh(); notify('Interview cancelled.') } catch (e) { setError(e.message) } }} />}/>
          <Route path="/resume" element={<ResumePage track={track} resumes={resumes} roles={roles} onRefresh={refresh} onError={setError} notify={notify} />}/>
          <Route path="/study" element={<StudyPage syllabi={syllabi} onRefresh={refresh} onError={setError} notify={notify} />}/>
          <Route path="/reports" element={<ReportsPage reports={reports} onOpen={openReport} />}/>
          <Route path="/reports/:id" element={<ReportRoute onBack={() => navigate('/reports')} onError={setError} onRetry={id => startRetry([id])} busy={busy} />}/>
          <Route path="/help" element={user ? <HelpPage user={user} notify={notify} onError={setError} onNavigate={navigate} /> : <div className="loading-card">Loading your workspace…</div>}/>
          <Route path="/settings" element={user ? <SettingsPage user={user} roles={roles} onSaved={u => { setUser(u); notify('Settings saved.') }} onTokenRotated={newToken => { saveToken(newToken); setToken(newToken) }} onDeleted={logout} notify={notify} onError={setError} /> : <div className="loading-card">Loading your workspace…</div>}/>
          <Route path="/admin" element={!user ? <div className="loading-card">Loading your workspace…</div> : user.is_admin ? <AdminPage user={user} notify={notify} onError={setError} /> : <Navigate to="/" replace />}/>
          <Route path="*" element={<Navigate to="/" replace />}/>
        </Routes>
      </main>
      <footer className="footer">InterviewAI <span>·</span> Practice feedback describes your submitted answers. It is not a hiring decision or a measure of personality. <span>·</span> <a href="/privacy">Privacy</a> <span>·</span> <a href="/terms">Terms</a></footer>
      {user && user.terms_accepted === false && <TermsUpdate onAccepted={setUser} onError={setError} />}
    </div>
    {moreOpen && <><div className="more-backdrop" onClick={() => setMoreOpen(false)}/><div className="more-sheet" role="menu" aria-label="More pages">{navItems.filter(item => !item[4]).map(([path, label, Icon]) => <button key={path} role="menuitem" aria-current={location.pathname === path ? 'page' : undefined} onClick={() => { setMoreOpen(false); navigate(path) }}><Icon size={20} aria-hidden="true"/>{label}</button>)}</div></>}
    {toast && <div className="toast" role="status"><Check size={16} weight="bold" aria-hidden="true"/> {toast}</div>}
  </div>
}

/** Loads the interview named in the URL so a session survives refresh and can be resumed by link. */
function SessionRoute({ cameraAllowed, onError, onEnd, onComplete }) {
  const { id } = useParams()
  const [interview, setInterview] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    request(`/interviews/${id}`).then(row => { if (active) setInterview(row) }).catch(e => { if (active) { setFailed(true); onError(e.message) } })
    return () => { active = false }
  }, [id, onError])
  if (failed) return <div className="panel"><Empty title="Interview not available" text="It may have been removed, or the link is incorrect."/></div>
  if (!interview || interview.id !== id) return <div className="loading-card">Loading interview…</div>
  if (interview.raw_status === 'completed' && interview.report_id) return <Navigate to={`/reports/${interview.report_id}`} replace />
  return <SessionPage key={interview.id} interview={interview} cameraAllowed={cameraAllowed} onChange={setInterview} onEnd={() => onEnd(id)} onComplete={() => onComplete(id)} onError={onError} />
}

function ReportRoute({ onBack, onError, onRetry, busy }) {
  const { id } = useParams()
  const [report, setReport] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    let timer
    let tries = 0
    // The model-written summary is added a little after the report is saved: re-check for up to ~2 minutes.
    const load = () => request(`/interviews/reports/${id}`).then(row => {
      if (!active) return
      setReport(row)
      if (row.summary?.status === 'pending' && tries++ < 12) timer = setTimeout(load, 10000)
    }).catch(e => { if (active && !tries) { setFailed(true); onError(e.message) } })
    load()
    return () => { active = false; clearTimeout(timer) }
  }, [id, onError])
  if (failed) return <div className="panel"><Empty title="Report not available" text="It may have been removed, or the link is incorrect."/></div>
  if (!report || report.id !== id) return <div className="loading-card">Loading report…</div>
  return <ReportPage report={report} onBack={onBack} onRetry={onRetry} busy={busy} onDownload={() => downloadFile(`/interviews/reports/${id}/pdf`, `interviewai-report-${id.slice(0, 8)}.pdf`).catch(e => onError(e.message))} />
}

export default App
