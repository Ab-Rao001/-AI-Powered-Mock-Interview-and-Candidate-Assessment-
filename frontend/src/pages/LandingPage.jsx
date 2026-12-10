// Public landing page at "/" for visitors who are not signed in. It is also rendered to static HTML at build time
// (scripts/prerender.mjs), so search engines and link previews see the full text without running JavaScript:
// keep it free of browser-only APIs during render. The text lives in lib/landingContent.js.

import { useEffect, useState } from 'react'
import { EXAMPLES, FAQ, FEATURES, GOVERNMENT_PRACTICE, GOVERNMENT_ROLES, GOVERNMENT_TOPICS, PAGE_TITLE, STEPS, TECH_ROLES, TECH_STYLES } from '../lib/landingContent'

function ExampleReport() {
  const [track, setTrack] = useState('government')  // civil service first: it is the main focus
  const example = EXAMPLES[track]
  return <figure className="lp-sample" aria-label="Example of a feedback report">
    <div className="lp-sample-tabs" role="tablist" aria-label="Example track">
      {Object.entries(EXAMPLES).map(([key, item]) => <button key={key} type="button" role="tab" aria-selected={track === key} className={track === key ? 'active' : ''} onClick={() => setTrack(key)}>{item.tab}</button>)}
    </div>
    <div className="lp-sample-head"><span className="lp-tag">Example report</span><span className="lp-sample-type">{example.type}</span></div>
    <p className="lp-sample-q">“{example.question}”</p>
    <ul className="lp-bars">
      {example.scores.map(([name, value]) => <li key={name}><span>{name}</span><i><b style={{ width: `${value}%` }} /></i><em>{value}</em></li>)}
    </ul>
    <div className="lp-sample-tip"><b>Panel follow-up</b><span>{example.followUp}</span></div>
    <div className="lp-sample-tip"><b>Next step</b><span>{example.tip}</span></div>
  </figure>
}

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
          <a href="#government">Civil service</a>
          <a href="#tech">Tech jobs</a>
          <a href="#how">How it works</a>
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
            <div className="lp-eyebrow">Mock interviews for Pakistan</div>
            <h1>Practise the interview before the interview.</h1>
            <p className="lp-lead">Panel-style practice for CSS, PMS, FPSC and PPSC, and realistic interviews for jobs in tech and business. Answer by typing or speaking, face follow-up questions, and get a scored report that shows exactly what to improve.</p>
            <div className="lp-cta">
              <a className="button primary lp-big" {...link('/signup')}>Start practising <span aria-hidden="true">→</span></a>
              <a className="button secondary lp-big" href="#how">See how it works</a>
            </div>
            <div className="lp-paths"><span>Preparing for</span><a href="#government">CSS / PMS</a><a href="#government">FPSC / PPSC</a><a href="#government">Government posts</a><a href="#tech">Tech jobs</a></div>
          </div>
          <ExampleReport />
        </div>
      </section>

      <section className="lp-section lp-gov" id="government" aria-labelledby="gov-title">
        <div className="lp-wrap">
          <div className="lp-section-head lp-wide-head">
            <div className="lp-eyebrow">Civil service and government</div>
            <h2 id="gov-title">Prepare for CSS, PMS, FPSC and PPSC panel interviews</h2>
            <p>A panel wants more than memorised facts: the constitutional provision behind your point, the institution responsible, a Pakistani example, and sound judgement under pressure. Practise exactly that, and see where your answers fall short.</p>
          </div>
          <div className="lp-gov-roles">
            {GOVERNMENT_ROLES.map(([title, text]) => <article key={title}><h3>{title}</h3><p>{text}</p></article>)}
          </div>
          <div className="lp-gov-grid">
            <div>
              <h3 className="lp-sub-title">What the panel asks</h3>
              <ul className="lp-topics">
                {GOVERNMENT_TOPICS.map(([topic, question]) => <li key={topic}><b>{topic}</b><span>“{question}”</span></li>)}
              </ul>
            </div>
            <div>
              <h3 className="lp-sub-title">Practice built for panels</h3>
              <ul className="lp-practice">
                {GOVERNMENT_PRACTICE.map(([title, text]) => <li key={title}><b>{title}</b><span>{text}</span></li>)}
              </ul>
              <a className="button primary lp-big lp-section-cta" {...link('/signup')}>Start a civil service interview <span aria-hidden="true">→</span></a>
            </div>
          </div>
        </div>
      </section>

      <section className="lp-section" id="tech" aria-labelledby="tech-title">
        <div className="lp-wrap lp-tech-grid">
          <div className="lp-section-head">
            <div className="lp-eyebrow">Jobs in tech and business</div>
            <h2 id="tech-title">Interviews for the job you want</h2>
            <p>From fresh graduates to experienced developers: questions shaped around the role, its requirements and, if you add it, your CV.</p>
            <a className="button secondary lp-big lp-section-cta" {...link('/signup')}>Start a job interview <span aria-hidden="true">→</span></a>
          </div>
          <div className="lp-tech-cards">
            <article><h3>Roles</h3><ul className="lp-chips">{TECH_ROLES.map(r => <li key={r}>{r}</li>)}</ul></article>
            <article><h3>Interview styles</h3><ul className="lp-chips">{TECH_STYLES.map(r => <li key={r}>{r}</li>)}</ul></article>
          </div>
        </div>
      </section>

      <section className="lp-section lp-tint" id="how" aria-labelledby="how-title">
        <div className="lp-wrap">
          <div className="lp-section-head"><div className="lp-eyebrow">How it works</div><h2 id="how-title">Three steps from nervous to prepared</h2></div>
          <ol className="lp-steps">
            {STEPS.map(([title, text], i) => <li key={title}><span className="lp-step-no">{String(i + 1).padStart(2, '0')}</span><h3>{title}</h3><p>{text}</p></li>)}
          </ol>
        </div>
      </section>

      <section className="lp-section" id="features" aria-labelledby="features-title">
        <div className="lp-wrap">
          <div className="lp-section-head"><div className="lp-eyebrow">Also included</div><h2 id="features-title">Everything you need to prepare in one place</h2></div>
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
            <li>It is practice feedback to help you improve, not a hiring or selection decision.</li>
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
          <h2>Your interview is a chance to show what you know.</h2>
          <p>Whether it is a commission panel or a job interview, practise for it one answer at a time.</p>
          <a className="button white lp-big" {...link('/signup')}>Create your account <span aria-hidden="true">→</span></a>
        </div>
      </section>
    </main>

    <footer className="lp-footer">
      <div className="lp-wrap lp-footer-grid">
        <div><a className="lp-brand" {...link('/')}><span className="brand-mark" aria-hidden="true">I</span><span>Interview<span className="brand-light">AI</span></span></a><p>Built for candidates preparing across Pakistan.</p></div>
        <nav aria-label="Footer"><a href="#government">CSS / PMS / FPSC / PPSC</a><a href="#tech">Tech jobs</a><a {...link('/login')}>Sign in</a><a {...link('/signup')}>Create account</a><a href="/privacy">Privacy Policy</a><a href="/terms">Terms of Service</a></nav>
      </div>
    </footer>
  </div>
}
