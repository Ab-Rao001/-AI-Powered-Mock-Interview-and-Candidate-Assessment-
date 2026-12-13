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
  return <><PageTitle eyebrow="HELP AND SUPPORT" title="How can we help?" description="Find answers to common questions or send a message to the support team."/><div className="help-grid"><section className="panel support-panel"><div className="panel-heading"><div><h2>Contact support</h2><p>Your message goes to the support team with your account email, so they can reply.</p></div></div><form onSubmit={submit}><Field label="Your email"><input type="email" readOnly value={user.email}/></Field><Field label="Subject"><input required minLength="3" maxLength="200" value={subject} onChange={event => setSubject(event.target.value)} placeholder="What do you need help with?"/></Field><Field label="Message"><textarea required minLength="10" maxLength="4000" rows={6} value={message} onChange={event => setMessage(event.target.value)} placeholder="Describe the issue or question…"/></Field><button className="button primary" disabled={busy}>{busy ? 'Sending…' : 'Send message'}</button></form></section><section className="panel faq-panel"><div className="panel-heading"><div><h2>Quick answers</h2><p>Common questions about how InterviewAI works.</p></div></div><details><summary>Which documents can I upload?</summary><p>CVs support PDF and DOCX. Study materials support PDF, DOCX, and TXT. Scanned image-only documents are not processed.</p></details><details><summary>Does voice mode record me?</summary><p>Voice answers are written down by the Whisper speech model on this app's own server while you speak. The audio is used only to write the text and is not stored; the microphone check only tests access.</p></details><details><summary>Does the score decide whether I’m hireable?</summary><p>No. Scores are practice feedback about the answers you submitted, not a hiring decision or a measure of personality.</p></details><details><summary>Can I get feedback on my camera presence?</summary><p>Yes. Turn on <i>Camera features</i> in Settings, then switch on <i>Camera coaching</i> during an interview and do the short camera check. Your browser measures eye contact, posture, framing and hand movement; only those numbers are saved, never the video. They appear in your report under Delivery &amp; presence and do not change your score.</p></details><button type="button" className="button secondary" onClick={() => onNavigate('/settings')}>Review privacy and consent settings</button></section></div></>
}
