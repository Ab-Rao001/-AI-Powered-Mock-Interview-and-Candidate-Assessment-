import { useState } from 'react'
import { request } from '../lib/api'
import { Field, PageTitle } from '../components/ui'

export default function HelpPage({ user, notify, onError, onNavigate }) {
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
  return <><PageTitle eyebrow="HELP AND SUPPORT" title="How can we help?" description="Find answers to common questions or save a support message to your account."/><div className="help-grid"><section className="panel support-panel"><div className="panel-heading"><div><h2>Contact support</h2><p>Your message is saved to your account with the email address shown.</p></div></div><form onSubmit={submit}><Field label="Your email"><input type="email" readOnly value={user.email}/></Field><Field label="Subject"><input required minLength="3" maxLength="200" value={subject} onChange={event => setSubject(event.target.value)} placeholder="What do you need help with?"/></Field><Field label="Message"><textarea required minLength="10" maxLength="4000" rows={6} value={message} onChange={event => setMessage(event.target.value)} placeholder="Describe the issue or question…"/></Field><button className="button primary" disabled={busy}>{busy ? 'Saving…' : 'Save message →'}</button></form></section><section className="panel faq-panel"><div className="panel-heading"><div><h2>Quick answers</h2><p>What to expect from the current website.</p></div></div><details><summary>Which documents can I upload?</summary><p>CVs support PDF and DOCX. Study materials support PDF, DOCX, and TXT. Scanned image-only documents are not processed.</p></details><details><summary>Does voice mode record me?</summary><p>Voice input uses browser speech recognition to fill your answer. The microphone pre-check only verifies access; it does not save audio.</p></details><details><summary>Does the score decide whether I’m hireable?</summary><p>No. Scores are practice feedback about the answers you submitted, not a hiring decision or a measure of personality.</p></details><details><summary>Can I use video or camera analysis?</summary><p>Not yet. Camera capture and visual analysis are not available in this website.</p></details><button type="button" className="button secondary" onClick={() => onNavigate('/settings')}>Review privacy and consent settings →</button></section></div></>
}
