import { fmtDate } from '../lib/api'
import { Empty } from '../components/ui'
import { Bell } from './icons'

export default function NotificationCenter({ rows, onSelect }) {
  const unread = rows.filter(item => !item.read).length
  return <details className="notification-center">
    <summary aria-label={`${unread} unread notifications`} title="Notifications"><Bell size={19} aria-hidden="true"/>{unread > 0 && <b>{unread > 9 ? '9+' : unread}</b>}</summary>
    <section className="notification-menu" aria-label="Notifications">
      <div className="notification-heading"><div><h2>Notifications</h2><p>{unread ? `${unread} unread` : 'You’re all caught up.'}</p></div></div>
      {rows.length ? <div className="notification-list">{rows.map(item => <button key={item.id} className={`notification-item ${item.read ? '' : 'unread'}`} onClick={event => { event.currentTarget.closest('details').open = false; onSelect(item) }}><span className="notification-dot"/><span className="notification-copy"><b>{item.message}</b><small>{fmtDate(item.created_at)}</small></span></button>)}</div> : <Empty icon={Bell} title="No notifications" text="Interview reminders and report updates will appear here."/>}
    </section>
  </details>
}
