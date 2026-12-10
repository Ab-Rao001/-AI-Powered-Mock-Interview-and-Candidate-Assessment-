import { useState } from 'react'
import { request } from '../lib/api'

// Shown to an account that accepted an older version of the Terms and Privacy Policy (or none, if it was
// created before they were recorded). The app stays behind it until the current version is accepted.
export default function TermsUpdate({ onAccepted, onError }) {
  const [busy, setBusy] = useState(false)
  const accept = async () => {
    setBusy(true)
    try { onAccepted(await request('/auth/accept-terms', { method: 'POST' })) } catch (e) { onError(e.message) } finally { setBusy(false) }
  }
  return <div className="live-progress-backdrop" role="dialog" aria-modal="true" aria-labelledby="terms-update-title">
    <div className="live-progress-card terms-update">
      <h2 id="terms-update-title">Our Terms and Privacy Policy</h2>
      <p>Please read the <a href="/terms" target="_blank" rel="noreferrer">Terms of Service</a> and the <a href="/privacy" target="_blank" rel="noreferrer">Privacy Policy</a>. They explain what we store, how the AI feedback works and how to download or delete your data.</p>
      <p className="muted">You can delete your account in Settings at any time.</p>
      <button className="button primary full" onClick={accept} disabled={busy}>{busy ? 'Saving…' : 'I accept →'}</button>
    </div>
  </div>
}
