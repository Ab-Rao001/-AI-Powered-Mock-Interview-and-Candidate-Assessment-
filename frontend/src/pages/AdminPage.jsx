import { useCallback, useEffect, useState } from 'react'
import { request } from '../lib/api'
import { Empty, Field, PageTitle } from '../components/ui'
import { ClockCounterClockwise, ListChecks, Plus, Question, UsersThree } from '../components/icons'

const TABS = [['overview', 'Overview'], ['users', 'Accounts'], ['roles', 'Job roles'], ['questions', 'Question bank'], ['support', 'Support'], ['audit', 'Audit log']]
const QUESTION_CATEGORIES = ['Technical', 'Behavioral', 'Coding challenge', 'System design', 'HR / General', 'Role knowledge', 'Case study', 'Government', 'Pakistan Affairs', 'General Knowledge', 'Current Affairs', 'Situational judgment']
const DIFFICULTIES = ['Beginner', 'Intermediate', 'Advanced']
const METHOD_LABELS = { ai: 'AI rubric (language model)', llm: 'AI rubric (language model)', model: 'Trained classifier', rules: 'Rule-based fallback' }
const fmt = value => value ? new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—'

export default function AdminPage({ user, notify, onError }) {
  const [tab, setTab] = useState('overview')
  return <>
    <PageTitle eyebrow="ADMINISTRATION" title="Platform admin" description="Manage accounts, job roles and the curated question bank. Every change is recorded in the audit log."/>
    <div className="segmented admin-tabs" role="tablist">{TABS.map(([key, label]) => <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{label}</button>)}</div>
    {tab === 'overview' && <Overview onError={onError}/>}
    {tab === 'users' && <Users me={user?.id} notify={notify} onError={onError}/>}
    {tab === 'roles' && <Roles notify={notify} onError={onError}/>}
    {tab === 'questions' && <Questions notify={notify} onError={onError}/>}
    {tab === 'support' && <Support onError={onError}/>}
    {tab === 'audit' && <Audit onError={onError}/>}
  </>
}

function useLoad(path, onError) {
  const [data, setData] = useState(null)
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let live = true
    request(path).then(result => { if (live) setData(result) }).catch(e => { if (live) onError(e.message) })
    return () => { live = false }
  }, [path, onError, version])
  const reload = useCallback(() => setVersion(v => v + 1), [])
  return [data, reload]
}

function Stat({ label, value, caption }) { return <div className="stat-card"><div className="stat-label">{label}</div><div className="stat-value">{value}</div><div className="stat-caption">{caption}</div></div> }

function Overview({ onError }) {
  const [data] = useLoad('/admin/overview', onError)
  if (!data) return <div className="loading-card">Loading platform statistics…</div>
  const peak = Math.max(1, ...data.daily.map(d => Math.max(d.interviews, d.signups)))
  const methods = Object.entries(data.answers_scored_by || {})
  const scored = methods.reduce((sum, [, n]) => sum + n, 0)
  return <>
    <div className="stats-grid">
      <Stat label="Accounts" value={data.users.total} caption={`${data.users.verified} verified · ${data.users.disabled} disabled`}/>
      <Stat label="Interviews" value={data.interviews.total} caption={`${data.interviews.by_status.completed || 0} completed`}/>
      <Stat label="Average score" value={data.average_score == null ? '—' : `${data.average_score}%`} caption={`${data.reports} reports generated`}/>
      <Stat label="Documents" value={data.documents.cvs + data.documents.study_materials} caption={`${data.documents.cvs} CVs · ${data.documents.study_materials} study materials`}/>
    </div>
    <div className="dashboard-grid">
      <section className="panel">
        <div className="panel-heading"><div><h2>Last 14 days</h2><p>Interviews and new accounts per day.</p></div></div>
        <div className="admin-bars" role="img" aria-label="Daily interviews and sign-ups for the last 14 days">
          {data.daily.map(day => <div key={day.date} className="admin-bar-day" title={`${day.date}: ${day.interviews} interviews, ${day.signups} sign-ups`}>
            <div className="admin-bar-pair"><i style={{ height: `${(day.interviews / peak) * 100}%` }}/><i className="alt" style={{ height: `${(day.signups / peak) * 100}%` }}/></div>
            <small>{day.date.slice(8)}</small>
          </div>)}
        </div>
        <div className="admin-legend"><span><i/>Interviews</span><span><i className="alt"/>Sign-ups</span></div>
      </section>
      <section className="panel">
        <div className="panel-heading"><div><h2>How answers were scored</h2><p>Which engine produced each answer score.</p></div></div>
        {scored ? methods.map(([method, count]) => <div className="focus-row" key={method}><div className="focus-label"><span>{METHOD_LABELS[method] || method}</span><b>{count}</b></div><div className="meter"><i style={{ width: `${(count / scored) * 100}%` }}/></div></div>) : <p className="muted">No answers scored yet.</p>}
        <div className="panel-heading admin-sub"><div><h2>Most practised roles</h2></div></div>
        {data.popular_roles.length ? data.popular_roles.map(r => <div className="review-row" key={r.role}><span>{r.role}</span><b>{r.interviews}</b></div>) : <p className="muted">No interviews yet.</p>}
      </section>
    </div>
  </>
}

function Users({ me, notify, onError }) {
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [data, load] = useLoad(`/admin/users?q=${encodeURIComponent(query)}&page=${page}`, onError)
  const patch = async (user, body, message) => {
    if (body.disabled && !window.confirm(`Disable ${user.email}? They will be signed out and cannot sign in until re-enabled.`)) return
    if (body.is_admin && !window.confirm(`Give ${user.email} administrator access?`)) return
    try { await request(`/admin/users/${user.id}`, { method: 'PATCH', body: JSON.stringify(body) }); notify(message); load() } catch (e) { onError(e.message) }
  }
  return <section className="panel">
    <div className="filters"><input value={query} onChange={e => { setQuery(e.target.value); setPage(1) }} placeholder="Search by name or email…" aria-label="Search accounts"/><span>{data ? `${data.total} account${data.total === 1 ? '' : 's'}` : ''}</span></div>
    {data?.users.length ? <div className="table-wrap"><table><thead><tr><th>Account</th><th>Joined</th><th>Interviews</th><th>Status</th><th>Actions</th></tr></thead><tbody>
      {data.users.map(u => <tr key={u.id}>
        <td><b>{u.full_name}</b><small className="cell-sub">{u.email}</small></td>
        <td>{fmt(u.created_at)}</td>
        <td>{u.interviews}<small className="cell-sub">{u.last_interview_at ? `last ${fmt(u.last_interview_at)}` : 'none yet'}</small></td>
        <td><span className={`status ${u.disabled ? '' : 'status-ready'}`}>{u.disabled ? 'Disabled' : u.locked ? 'Locked (failed sign-ins)' : u.email_verified ? 'Active' : 'Unverified'}</span>{u.is_admin && <small className="cell-sub">Administrator</small>}</td>
        <td>{u.id === me ? <span className="muted">You</span> : <div className="history-actions">
          <button className="text-button" onClick={() => patch(u, { disabled: !u.disabled }, u.disabled ? 'Account re-enabled.' : 'Account disabled.')}>{u.disabled ? 'Enable' : 'Disable'}</button>
          <button className="text-button" onClick={() => patch(u, { is_admin: !u.is_admin }, u.is_admin ? 'Admin access removed.' : 'Admin access granted.')}>{u.is_admin ? 'Remove admin' : 'Make admin'}</button>
        </div>}</td>
      </tr>)}
    </tbody></table></div> : <Empty icon={UsersThree} title="No accounts found" text="Try another search."/>}
    {data?.pages > 1 && <div className="admin-pager"><button className="button secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button><span>Page {page} of {data.pages}</span><button className="button secondary" disabled={page >= data.pages} onClick={() => setPage(p => p + 1)}>Next</button></div>}
  </section>
}

const EMPTY_ROLE = { role_name: '', category: 'technical', description: '', requirements: '', coding_role: false, active: true }

function Roles({ notify, onError }) {
  const [roles, load] = useLoad('/admin/roles', onError)
  const [editing, setEditing] = useState(null)
  const save = async event => {
    event.preventDefault()
    const { id, interviews: _count, ...body } = editing
    try {
      await request(id ? `/admin/roles/${id}` : '/admin/roles', { method: id ? 'PATCH' : 'POST', body: JSON.stringify(body) })
      notify(id ? 'Role updated.' : 'Role added.'); setEditing(null); load()
    } catch (e) { onError(e.message) }
  }
  const set = (key, value) => setEditing(r => ({ ...r, [key]: value }))
  return <>
    {editing && <section className="panel admin-form"><form onSubmit={save}>
      <div className="panel-heading"><div><h2>{editing.id ? 'Edit role' : 'Add a job role'}</h2><p>Requirements drive CV matching, question generation and research.</p></div></div>
      <div className="field-grid">
        <Field label="Role name"><input required minLength={2} maxLength={150} value={editing.role_name} onChange={e => set('role_name', e.target.value)}/></Field>
        <Field label="Category"><select value={editing.category} onChange={e => set('category', e.target.value)}><option value="technical">Technical</option><option value="government">Government</option></select></Field>
      </div>
      <Field label="Description"><textarea rows={2} maxLength={2000} value={editing.description} onChange={e => set('description', e.target.value)}/></Field>
      <Field label="Requirements" hint="Comma-separated skills and knowledge areas."><textarea rows={2} maxLength={2000} value={editing.requirements} onChange={e => set('requirements', e.target.value)}/></Field>
      <label className="topic-check"><input type="checkbox" checked={editing.coding_role} onChange={e => set('coding_role', e.target.checked)}/>Coding role (adds coding challenges)</label>{' '}
      <label className="topic-check"><input type="checkbox" checked={editing.active} onChange={e => set('active', e.target.checked)}/>Offered for new practice</label>
      <div className="setup-footer"><span>Retired roles stay in past interviews and reports.</span><div className="history-actions"><button type="button" className="button secondary" onClick={() => setEditing(null)}>Cancel</button><button className="button primary">Save role</button></div></div>
    </form></section>}
    <section className="panel">
      <div className="panel-heading"><div><h2>Job roles</h2><p>{roles ? `${roles.filter(r => r.active).length} active of ${roles.length}` : ''}</p></div><button className="button primary" onClick={() => setEditing({ ...EMPTY_ROLE })}><Plus size={16} aria-hidden="true"/> Add role</button></div>
      {roles?.length ? <div className="table-wrap"><table><thead><tr><th>Role</th><th>Category</th><th>Requirements</th><th>Interviews</th><th>Status</th><th/></tr></thead><tbody>
        {roles.map(r => <tr key={r.id}><td><b>{r.role_name}</b>{r.coding_role && <small className="cell-sub">Coding role</small>}</td><td className="cap">{r.category}</td><td className="cell-wrap"><small>{r.requirements || '—'}</small></td><td>{r.interviews}</td><td><span className={`status ${r.active ? 'status-ready' : ''}`}>{r.active ? 'Active' : 'Retired'}</span></td><td><button className="text-button" onClick={() => setEditing({ ...r })}>Edit</button></td></tr>)}
      </tbody></table></div> : <div className="loading-card">Loading roles…</div>}
    </section>
  </>
}

const EMPTY_QUESTION = { question: '', category: 'Technical', difficulty: 'Intermediate', topic: '', points: '', roles: ['*'], active: true }

function Questions({ notify, onError }) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const [rows, load] = useLoad(`/admin/questions?q=${encodeURIComponent(query)}&category=${encodeURIComponent(category)}`, onError)
  const [roles] = useLoad('/admin/roles', onError)
  const [editing, setEditing] = useState(null)
  const set = (key, value) => setEditing(r => ({ ...r, [key]: value }))
  const save = async event => {
    event.preventDefault()
    const { id, ...body } = editing
    try {
      await request(id ? `/admin/questions/${id}` : '/admin/questions', { method: id ? 'PATCH' : 'POST', body: JSON.stringify(body) })
      notify(id ? 'Question updated.' : 'Question added to the bank.'); setEditing(null); load()
    } catch (e) { onError(e.message) }
  }
  const toggle = async row => {
    try { await request(`/admin/questions/${row.id}`, { method: 'PATCH', body: JSON.stringify({ ...row, active: !row.active }) }); load() } catch (e) { onError(e.message) }
  }
  const forAll = editing?.roles.includes('*')
  return <>
    {editing && <section className="panel admin-form"><form onSubmit={save}>
      <div className="panel-heading"><div><h2>{editing.id ? 'Edit question' : 'Add a bank question'}</h2><p>Bank questions are used when candidates choose the curated bank, and as a fallback when AI generation is unavailable.</p></div></div>
      <Field label="Question"><textarea required minLength={15} maxLength={1000} rows={3} value={editing.question} onChange={e => set('question', e.target.value)}/></Field>
      <div className="field-grid">
        <Field label="Category"><select value={editing.category} onChange={e => set('category', e.target.value)}>{QUESTION_CATEGORIES.map(c => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Difficulty"><select value={editing.difficulty} onChange={e => set('difficulty', e.target.value)}>{DIFFICULTIES.map(d => <option key={d}>{d}</option>)}</select></Field>
        <Field label="Topic"><input maxLength={150} value={editing.topic} onChange={e => set('topic', e.target.value)}/></Field>
        <Field label="Roles"><select value={forAll ? '*' : 'some'} onChange={e => set('roles', e.target.value === '*' ? ['*'] : [])}><option value="*">Every role</option><option value="some">Selected roles</option></select></Field>
      </div>
      {!forAll && <div className="topic-list">{(roles || []).map(r => <label key={r.id} className="topic-check"><input type="checkbox" checked={editing.roles.includes(r.role_name)} onChange={e => set('roles', e.target.checked ? [...editing.roles, r.role_name] : editing.roles.filter(x => x !== r.role_name))}/>{r.role_name}</label>)}</div>}
      <Field label="Key points of a good answer" hint="Used by the scorer as the reference answer."><textarea rows={2} maxLength={1500} value={editing.points} onChange={e => set('points', e.target.value)}/></Field>
      <label className="topic-check"><input type="checkbox" checked={editing.active} onChange={e => set('active', e.target.checked)}/>Active</label>
      <div className="setup-footer"><span>Changes reach new interviews within a minute.</span><div className="history-actions"><button type="button" className="button secondary" onClick={() => setEditing(null)}>Cancel</button><button className="button primary">Save question</button></div></div>
    </form></section>}
    <section className="panel">
      <div className="filters"><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search questions or topics…" aria-label="Search questions"/><select aria-label="Filter by category" value={category} onChange={e => setCategory(e.target.value)}><option value="">All categories</option>{QUESTION_CATEGORIES.map(c => <option key={c}>{c}</option>)}</select><span>{rows ? `${rows.length} question${rows.length === 1 ? '' : 's'}` : ''}</span><button className="button primary" onClick={() => setEditing({ ...EMPTY_QUESTION })}><Plus size={16} aria-hidden="true"/> Add question</button></div>
      {rows?.length ? <div className="table-wrap"><table><thead><tr><th>Question</th><th>Category</th><th>Roles</th><th>Status</th><th/></tr></thead><tbody>
        {rows.map(q => <tr key={q.id}><td className="cell-wrap cell-question"><b>{q.question}</b><small className="cell-sub">{[q.topic, q.difficulty].filter(Boolean).join(' · ')}</small></td><td className="cap">{q.category}</td><td className="cell-wrap"><small>{q.roles.includes('*') ? 'Every role' : q.roles.join(', ')}</small></td><td><button className={`status ${q.active ? 'status-ready' : ''}`} onClick={() => toggle(q)} title="Click to toggle">{q.active ? 'Active' : 'Inactive'}</button></td><td><button className="text-button" onClick={() => setEditing({ ...q })}>Edit</button></td></tr>)}
      </tbody></table></div> : rows ? <Empty icon={ListChecks} title="No questions found" text="Try another search or add one."/> : <div className="loading-card">Loading the question bank…</div>}
    </section>
  </>
}

function Support({ onError }) {
  const [rows] = useLoad('/admin/support', onError)
  if (!rows) return <div className="loading-card">Loading messages…</div>
  return <section className="panel">{rows.length ? rows.map(m => <details key={m.id} className="admin-message"><summary><b>{m.subject}</b><span>{m.email} · {fmt(m.created_at)}</span></summary><p>{m.body}</p></details>) : <Empty icon={Question} title="No support messages" text="Messages sent from Help & support appear here."/>}</section>
}

function Audit({ onError }) {
  const [page, setPage] = useState(1)
  const [data] = useLoad(`/admin/audit?page=${page}`, onError)
  if (!data) return <div className="loading-card">Loading the audit log…</div>
  const pages = Math.max(1, Math.ceil(data.total / 50))
  return <section className="panel">
    {data.events.length ? <div className="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Detail</th></tr></thead><tbody>
      {data.events.map(e => <tr key={e.id}><td>{fmt(e.created_at)}</td><td>{e.actor_email}</td><td><span className="status">{e.action}</span></td><td><small>{Object.entries(e.detail).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : v}`).join(' · ')}</small></td></tr>)}
    </tbody></table></div> : <Empty icon={ClockCounterClockwise} title="No administrative actions yet" text="Changes to accounts, roles and questions will be listed here."/>}
    {pages > 1 && <div className="admin-pager"><button className="button secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Newer</button><span>Page {page} of {pages}</span><button className="button secondary" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Older</button></div>}
  </section>
}
