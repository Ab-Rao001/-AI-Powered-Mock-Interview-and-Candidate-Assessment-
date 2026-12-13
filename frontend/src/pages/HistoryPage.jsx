import { useState } from 'react'
import { fmtDate, localDateTimeInput, statusLabel } from '../lib/api'
import { PageTitle, Empty } from '../components/ui'
import { ClockCounterClockwise, Plus } from '../components/icons'

export default function HistoryPage({ rows, onOpen, onReport, onNew, onReschedule, onCancel }) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('all')
  const [category, setCategory] = useState('all')
  const [dates, setDates] = useState({ from: '', to: '' })
  const [rescheduleValues, setRescheduleValues] = useState({})
  const [minDate] = useState(() => localDateTimeInput())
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
    return row.scheduled_at ? localDateTimeInput(new Date(row.scheduled_at)) : ''
  }
  return <><PageTitle eyebrow="YOUR PRACTICE JOURNEY" title="Interview history" description="Revisit past sessions and pick up where you left off." action={<button className="button primary" onClick={onNew}><Plus size={16} aria-hidden="true"/> New interview</button>}/><section className="panel"><div className="filters"><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search by role or type…" aria-label="Search interviews"/><select aria-label="Filter by status" value={status} onChange={e => setStatus(e.target.value)}><option value="all">All statuses</option><option value="ready">Ready</option><option value="scheduled">Scheduled</option><option value="in progress">In progress</option><option value="paused">Paused</option><option value="incomplete">Incomplete</option></select><select aria-label="Filter by interview type" value={category} onChange={e => setCategory(e.target.value)}><option value="all">All types</option>{categories.map(type => <option key={type}>{type}</option>)}</select><label className="filter-date"><span>From</span><input type="date" max={dates.to || undefined} value={dates.from} onChange={e => setDates(d => ({ ...d, from: e.target.value }))}/></label><label className="filter-date"><span>To</span><input type="date" min={dates.from || undefined} value={dates.to} onChange={e => setDates(d => ({ ...d, to: e.target.value }))}/></label><span role="status">{filtered.length} session{filtered.length === 1 ? '' : 's'}</span></div>{filtered.length ? <div className="table-wrap"><table className="history-table"><thead><tr><th>Role</th><th>Type / difficulty</th><th>Date</th><th>Progress</th><th>Status</th><th>Result</th></tr></thead><tbody>{filtered.map(row => <tr key={row.id}><td className="cell-title"><b>{row.role_name}</b></td><td data-label="Type"><span>{row.interview_type}<small className="cell-sub">{row.difficulty}</small></span></td><td data-label="Date">{fmtDate(row.started_at || row.scheduled_at)}</td><td data-label="Progress"><span className="num">{Math.min(row.answered_count || 0, row.question_count || 0)}/{row.question_count || 0}</span></td><td data-label="Status"><span className={`status ${row.status === 'Ready' ? 'status-ready' : ''}`}>{statusLabel(row.status)}</span></td><td className="cell-action">{row.report_id ? <button className="text-button" onClick={() => onReport(row.report_id)}>View report</button> : row.status === 'Scheduled' ? <div className="history-actions"><details><summary>Reschedule</summary><div className="reschedule-pop"><input type="datetime-local" min={minDate} value={initialReschedule(row)} onChange={e => setRescheduleValues(v => ({ ...v, [row.id]: e.target.value }))}/><button className="button secondary small-button" disabled={!initialReschedule(row)} onClick={() => initialReschedule(row) && onReschedule(row.id, new Date(initialReschedule(row)).toISOString())}>Save date</button></div></details><button className="text-button cancel-link" onClick={() => onCancel(row.id)}>Cancel</button></div> : row.status === 'In progress' || row.status === 'Paused' ? <button className="text-button" onClick={() => onOpen(row.id)}>Continue</button> : <span className="muted">—</span>}</td></tr>)}</tbody></table></div> : <Empty icon={ClockCounterClockwise} title="No sessions found" text={rows.length ? 'No session matches these filters. Clear a filter to see more.' : 'Your interviews will be listed here.'} action={<button className="button secondary" onClick={onNew}>Set up interview</button>}/>}</section></>
}
