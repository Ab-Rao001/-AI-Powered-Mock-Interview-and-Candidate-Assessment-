// Public landing page at "/" for visitors who are not signed in. It is also rendered to static HTML at build time
// (scripts/prerender.mjs), so search engines and link previews see the full text without running JavaScript:
// keep it free of browser-only APIs during render. Every statement describes what the app really does.

import { useEffect } from 'react'
import { EXAMPLE_SCORES, FAQ, FEATURES, GOVERNMENT_ROLES, PAGE_TITLE, STEPS, TECH_ROLES } from '../lib/landingContent'

export default function LandingPage({ onNavigate, isStatic = false }) {
  useEffect(() => { document.title = PAGE_TITLE }, [])  // the static HTML carries the same title
  // Links work as plain links in the static HTML; once the app is running they navigate without a reload.
  const link = to => ({
    href: to,
    onClick: onNavigate ? e => {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
      e.preventDefault(); onNavigate(to)
    } : undefined,
  })
  return <div className="landing" data-static={isStatic ? '' : undefined}>
    <header className="lp-header">
      <div className="lp-wrap lp-nav">
        <a className="lp-brand" {...link('/')}><span className="brand-mark" aria-hidden="true">I</span><span>Interview<span className="brand-light">AI</span></span></a>
        <nav className="lp-links" aria-label="Page sections">
          <a href="#how">How it works</a>
          <a href="#tracks">Who it is for</a>
          <a href="#features">Features</a>
          <a href="#faq">FAQ</a>
        </nav>
        <div className="lp-actions">
          <a className="lp-signin" {...link('/login')}>Sign in</a>
          <a className="button primary" {...link('/signup')}><span className="lp-long">Start practising</span><span className="lp-short">Sign up</span></a>
        </div>
      </div>
    </header>

    <main>
      <section className="lp-hero">
        <div className="lp-wrap lp-hero-grid">
          <div className="lp-hero-copy">
            <div className="lp-eyebrow">Mock interview practice for Pakistan</div>
            <h1>Practise the interview before the interview.</h1>
            <p className="lp-lead">Realistic mock interviews for jobs in tech and business, and for CSS, PMS, FPSC and PPSC. Answer by typing or speaking, face follow-up questions, and get a scored report that shows exactly what to improve.</p>
            <div className="lp-cta">
              <a className="button primary lp-big" {...link('/signup')}>Start practising <span aria-hidden="true">→</span></a>
              <a className="button secondary lp-big" href="#how">See how it works</a>
            </div>
            <p className="lp-note">Works in your browser on phone and laptop. Nothing to install.</p>
          </div>
          <figure className="lp-sample" aria-label="Example of a feedback report">
            <div className="lp-sample-head"><span className="lp-tag">Example report</span><span className="lp-sample-type">Technical · Intermediate</span></div>
            <p className="lp-sample-q">“How do you make sure your code stays reliable as a project grows?”</p>
            <ul className="lp-bars">
              {EXAMPLE_SCORES.map(([name, value]) => <li key={name}><span>{name}</span><i><b style={{ width: `${value}%` }} /></i><em>{value}</em></li>)}
            </ul>
            <div className="lp-sample-tip"><b>Next step</b><span>Explain how code reviews catch problems that tests miss, with one example from your work.</span></div>
          </figure>
        </div>
      </section>

      <section className="lp-section" id="how" aria-labelledby="how-title">
        <div className="lp-wrap">
          <div className="lp-section-head"><div className="lp-eyebrow">How it works</div><h2 id="how-title">Three steps from nervous to prepared</h2></div>
          <ol className="lp-steps">
            {STEPS.map(([title, text], i) => <li key={title}><span className="lp-step-no">{String(i + 1).padStart(2, '0')}</span><h3>{title}</h3><p>{text}</p></li>)}
          </ol>
        </div>
      </section>

      <section className="lp-section lp-tint" id="tracks" aria-labelledby="tracks-title">
        <div className="lp-wrap">
          <div className="lp-section-head"><div className="lp-eyebrow">Who it is for</div><h2 id="tracks-title">Built for the interviews people in Pakistan actually face</h2></div>
          <div className="lp-tracks">
            <article className="lp-track">
              <h3>Jobs in tech and business</h3>
              <p>Technical, behavioural, HR and system design interviews, and coding challenges in JavaScript, Python, Java or C++.</p>
              <ul className="lp-chips">{TECH_ROLES.map(r => <li key={r}>{r}</li>)}</ul>
            </article>
            <article className="lp-track" id="government">
              <h3>Civil service and government</h3>
              <p>Panel-style questions on Pakistan Affairs, current affairs, general knowledge, situational judgement and the role itself.</p>
              <ul className="lp-chips">{GOVERNMENT_ROLES.map(r => <li key={r}>{r}</li>)}</ul>
            </article>
          </div>
        </div>
      </section>

      <section className="lp-section" id="features" aria-labelledby="features-title">
        <div className="lp-wrap">
          <div className="lp-section-head"><div className="lp-eyebrow">Features</div><h2 id="features-title">Everything you need to prepare in one place</h2></div>
          <div className="lp-features">
            {FEATURES.map(([title, text]) => <article key={title}><h3>{title}</h3><p>{text}</p></article>)}
          </div>
        </div>
      </section>

      <section className="lp-section lp-trust" aria-labelledby="trust-title">
        <div className="lp-wrap lp-trust-grid">
          <div><div className="lp-eyebrow">Honest feedback</div><h2 id="trust-title">Feedback you can trust, and data you control</h2></div>
          <ul>
            <li>Every score says how it was produced: by an AI model, a trained model or rule-based estimates.</li>
            <li>Answers are judged on what you said, never on personality, emotions or appearance.</li>
            <li>It is practice feedback to help you improve, not a hiring decision.</li>
            <li>Download all your data or delete your account at any time.</li>
          </ul>
        </div>
      </section>

      <section className="lp-section" id="faq" aria-labelledby="faq-title">
        <div className="lp-wrap lp-faq-wrap">
          <div className="lp-section-head"><div className="lp-eyebrow">FAQ</div><h2 id="faq-title">Common questions</h2></div>
          <div className="lp-faq">
            {FAQ.map(([q, a]) => <details key={q}><summary>{q}</summary><p>{a}</p></details>)}
          </div>
        </div>
      </section>

      <section className="lp-final">
        <div className="lp-wrap">
          <h2>Your next interview is a chance to show what you know.</h2>
          <p>Practise for it, one answer at a time.</p>
          <a className="button white lp-big" {...link('/signup')}>Create your account <span aria-hidden="true">→</span></a>
        </div>
      </section>
    </main>

    <footer className="lp-footer">
      <div className="lp-wrap lp-footer-grid">
        <div><a className="lp-brand" {...link('/')}><span className="brand-mark" aria-hidden="true">I</span><span>Interview<span className="brand-light">AI</span></span></a><p>Built for candidates preparing across Pakistan.</p></div>
        <nav aria-label="Footer"><a {...link('/login')}>Sign in</a><a {...link('/signup')}>Create account</a><a href="/privacy">Privacy Policy</a><a href="/terms">Terms of Service</a></nav>
      </div>
    </footer>
  </div>
}
