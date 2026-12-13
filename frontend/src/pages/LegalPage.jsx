import { useEffect, useState } from 'react'
import { request } from '../lib/api'

// The Privacy Policy and Terms describe what this installation actually does. Which outside services receive
// data depends on the server's configuration, so those parts come from GET /auth/legal (backend/app/legal.py).
// Change TERMS_VERSION there whenever these texts change in substance: every account is asked to accept again.

const NAMES = list => list.length > 1 ? `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}` : list.join('')

const VERSION_DATE = version => {
  const d = new Date(`${version}T00:00:00`)
  return Number.isNaN(d.getTime()) ? version : d.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

function Operator({ facts }) {
  const name = facts.operator_name || 'The operator of this service'
  return <>{name}{facts.operator_address ? `, ${facts.operator_address}` : ''}</>
}

function Contact({ facts }) {
  return facts.contact_email ? <a href={`mailto:${facts.contact_email}`}>{facts.contact_email}</a> : <span>the contact address shown by the operator</span>
}

function Privacy({ facts }) {
  const app = facts.app_name
  return <>
    <h2>1. Who we are</h2>
    <p><Operator facts={facts}/> (“we”, “us”) runs {app}{facts.public_app_url ? <> at <a href={facts.public_app_url}>{facts.public_app_url}</a></> : null}. We decide how the personal data described here is used. Questions about this policy or your data: <Contact facts={facts}/>.</p>

    <h2>2. What we collect</h2>
    <ul>
      <li><b>Your account:</b> name, email address, password (stored only as a bcrypt hash, never in readable form), when you signed up, and which version of these documents you accepted.</li>
      <li><b>Profile details you choose to add:</b> education, field of study, experience level, target role, a professional summary and profile links.</li>
      <li><b>Documents you upload:</b> CVs and study material (PDF, DOCX or TXT, up to {facts.max_upload_mb} MB each), the text we extract from them, and the analyses we produce, such as role fit and suggested topics.</li>
      <li><b>Your practice:</b> the questions you are asked, the answers you type or dictate, how long you took, the scores, feedback and reports (including PDF copies), and your practice plan.</li>
      <li><b>Voice, only if you turn it on:</b> while you record (or, in hands-free mode, while the microphone is listening for your answer), your speech is sent to our server in short pieces and turned into text by a speech model running on our server. The recordings themselves are not stored. Your browser also measures how loud your voice was and how much its pitch varied; the sound used for that never leaves your device. We keep the transcript (your answer) and simple speaking measures such as pace, pauses, filler words, loudness and pitch variation.</li>
      <li><b>Camera, only if you turn it on:</b> with camera features allowed in Settings and camera coaching switched on in a session, your browser analyses the camera picture on your device. The video is never recorded, stored or sent to our server. For each answer we keep only a few measurements, such as the share of time you faced the camera, sat upright, stayed in the frame or moved your hands, how often you touched your face, and whether another face was in view, with coaching notes based on them. These describe what was visible; {app} never estimates emotions, confidence or personality from them, and they do not affect your score. They are included in your data export and deleted with your account.</li>
      <li><b>Messages to support</b> and the in-app notifications we send you.</li>
      <li><b>Security records:</b> failed sign-in counts and temporary lockouts. Our web server’s logs record IP addresses, the pages requested and the browser type. We use these only for security and troubleshooting and keep them no longer than needed for that.</li>
    </ul>

    <h2>3. How we use it</h2>
    <ul>
      <li>To provide the service you ask for: writing interview questions, scoring and explaining your answers, analysing your CV against a role, building reports and your practice plan.</li>
      <li>To research a role, we send only the role’s name (never your personal data) to Wikipedia{facts.web_search ? ' and a web search service' : ''}.{facts.news_feeds && ' For current-affairs questions we read the public news feeds of APP, Dawn, Business Recorder and The Express Tribune; nothing about you is sent to them.'}</li>
      <li>To send account emails{facts.email ? '' : ' (when email is set up)'}: address verification, password resets, and reminders or report notices if you leave email notifications on.</li>
      <li>To keep accounts safe: sign-in limits, {facts.captcha ? 'bot checks, ' : ''}and a log of administrators’ actions.</li>
    </ul>
    <p>We do <b>not</b> sell your data, show advertising, or use analytics or tracking cookies. We do <b>not</b> use your CVs, documents or answers to train AI models. If we ever want to, we will ask for your separate, opt-in permission first.</p>

    <h2>4. Artificial intelligence</h2>
    {facts.cloud_ai.length
      ? <p>Questions, scores and feedback are produced by AI. This installation uses AI models on our own servers and also {NAMES(facts.cloud_ai)}, when our own models are unavailable or busy: the text of your CV, study material and answers may be sent to {facts.cloud_ai.length > 1 ? 'these providers' : 'this provider'} to produce them, under {facts.cloud_ai.length > 1 ? 'their' : 'its'} API terms.</p>
      : <p>Questions, scores and feedback are produced by AI models that run on our own servers. Your CV, documents and answers are not sent to outside AI companies.</p>}
    {facts.cloud_ai_questions?.length > 0 && <p>{NAMES(facts.cloud_ai_questions)} may also write interview questions from a role’s description, research sources and the news. It never receives your CV, documents or answers, because it may use what it receives to improve its products.</p>}
    <p>Automated scores are practice guidance. They can be wrong, they are not a hiring decision, and they are not a measure of your personality, intelligence or employability. Every report says how each score was produced.</p>

    <h2>5. Who else receives data</h2>
    <ul>
      <li>The company that hosts our servers, which stores the data for us.</li>
      {facts.email && <li>Our email delivery provider, which receives your email address and the message we send you.</li>}
      {facts.captcha && <li>Cloudflare Turnstile, which receives your IP address and browser signals when you sign up, sign in or reset a password, to tell people from automated bots.</li>}
      {[...facts.cloud_ai, ...(facts.cloud_ai_questions || [])].map(name => <li key={name}>{name}, as described in section 4.</li>)}
      <li>Administrators of {app} can see account details (name, email, sign-up date, status), messages you send to support, and platform totals. They cannot open your CVs, documents or answers in the app.</li>
      <li>Authorities, only where the law requires it.</li>
    </ul>

    <h2>6. How long we keep it</h2>
    <p>We keep your data while your account exists. You can delete any uploaded document at any time. When you delete your account, we immediately delete your account, profile, CVs, study material, interviews, answers, reports, notifications and support messages from the live system, including the uploaded files. Copies in our database backups are overwritten within {facts.backup_retention_days} days. Entries in the administrators’ action log that name an administrator are kept.</p>

    <h2>7. Your choices and rights</h2>
    <ul>
      <li><b>See and download:</b> Settings → Export my data gives you everything we store about your account in one file.</li>
      <li><b>Correct:</b> edit your profile in Settings.</li>
      <li><b>Delete:</b> Settings → Delete my account, or delete single documents where you uploaded them.</li>
      <li><b>Withdraw consent:</b> turn off voice input or email notifications in Settings at any time.</li>
      <li>For anything else, write to <Contact facts={facts}/>. We reply within 30 days.</li>
    </ul>

    <h2>8. Security</h2>
    <p>Connections are encrypted (HTTPS). Passwords are hashed. Your sign-in is kept in your browser’s storage; changing or resetting your password signs out every other device. Repeated failed sign-ins lock the account for a while. The server checks that every document, interview and report belongs to the account asking for it. No system is perfectly secure; if a breach affects your data, we will tell you.</p>

    <h2>9. Age</h2>
    <p>{app} is for people aged 16 and over.</p>

    <h2>10. Changes</h2>
    <p>When we change this policy in a way that matters, we update the date above and ask you to accept the new version the next time you use {app}.</p>
  </>
}

function Terms({ facts }) {
  const app = facts.app_name
  return <>
    <h2>1. Agreement</h2>
    <p>These Terms are an agreement between you and <Operator facts={facts}/> (“we”, “us”), who runs {app}. By creating an account you accept them and our <a href="/privacy">Privacy Policy</a>.</p>

    <h2>2. What {app} is</h2>
    <p>{app} is an interview practice tool. It writes practice questions for a role, scores your answers, explains the scores and tracks your progress. The feedback is produced automatically and can be wrong or incomplete. It is not a hiring decision, a certification or a prediction of any real interview or exam result. Government-exam practice is based on general knowledge and the sources shown with each question, which may not match the current official syllabus. We do not promise any job, admission or exam outcome.</p>

    <h2>3. Your account</h2>
    <ul>
      <li>You must be at least 16 years old.</li>
      <li>Give your real name and an email address you control. One account per person.</li>
      <li>Keep your password private. You are responsible for what happens in your account; tell us at once at <Contact facts={facts}/> if you think someone else has used it.</li>
    </ul>

    <h2>4. Your content</h2>
    <p>Your CVs, documents and answers remain yours. You allow us to store and process them only to provide {app} to you, as the Privacy Policy describes. Upload only material you have the right to use: not someone else’s CV without their permission, not an employer’s confidential documents, and not material you are not allowed to share.</p>

    <h2>5. Acceptable use</h2>
    <p>Do not:</p>
    <ul>
      <li>break the law or use {app} to harm anyone;</li>
      <li>try to get into other people’s accounts or data, or test, attack or overload the service;</li>
      <li>create accounts automatically, scrape the service, or get around its limits or security checks;</li>
      <li>use {app} to get help during a real interview, exam or assessment where that is not allowed;</li>
      <li>send abusive or misleading messages to support.</li>
    </ul>

    <h2>6. The service</h2>
    <p>{app} is currently free. If paid features are added, the price will be shown before you pay and these Terms will be updated. We work to keep the service available and correct but cannot guarantee that it will always be available or free of errors. We may change or remove features. We may suspend an account that breaks these Terms or puts the service or other users at risk.</p>

    <h2>7. Responsibility</h2>
    <p>{app} is provided “as is”. As far as the law allows, we are not responsible for indirect or consequential losses, or for decisions you make based on automated feedback. Nothing in these Terms limits rights that the law does not allow us to limit.</p>

    <h2>8. Ending</h2>
    <p>You can stop at any time and delete your account in Settings, which deletes your data as the Privacy Policy describes.</p>

    <h2>9. Law and contact</h2>
    <p>These Terms are governed by the laws of Pakistan. If we change them in a way that matters, we will ask you to accept the new version in {app}. Questions: <Contact facts={facts}/>.</p>
  </>
}

export default function LegalPage({ kind }) {
  const [facts, setFacts] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => { request('/auth/legal').then(setFacts, () => setFailed(true)) }, [])
  const title = kind === 'terms' ? 'Terms of Service' : 'Privacy Policy'
  useEffect(() => { document.title = facts ? `${title} · ${facts.app_name}` : title }, [title, facts])
  return <div className="legal-page">
    <header className="legal-head">
      <a className="brand" href="/"><span className="brand-mark">I</span><span>Interview<span className="brand-light">AI</span></span></a>
      <nav><a href="/privacy" aria-current={kind !== 'terms' ? 'page' : undefined}>Privacy</a><a href="/terms" aria-current={kind === 'terms' ? 'page' : undefined}>Terms</a></nav>
    </header>
    <article className="legal-body">
      <h1>{title}</h1>
      {failed && <div className="alert">This page could not be loaded. Check your connection and try again.</div>}
      {!facts && !failed && <p className="muted">Loading…</p>}
      {facts && <>
        <p className="legal-version">Version of {VERSION_DATE(facts.terms_date || facts.terms_version)}</p>
        {!facts.operator_name && <div className="alert">This installation has not set its operator’s name and contact address (OPERATOR_NAME and CONTACT_EMAIL). They are required before it is offered to the public.</div>}
        {kind === 'terms' ? <Terms facts={facts}/> : <Privacy facts={facts}/>}
      </>}
      <p className="legal-back"><a href="/">← Back to {facts?.app_name || 'the app'}</a></p>
    </article>
  </div>
}
