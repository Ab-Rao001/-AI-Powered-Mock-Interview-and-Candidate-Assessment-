// Public landing page at "/" for visitors who are not signed in. It is also rendered to static HTML at build time
// (scripts/prerender.mjs), so search engines and link previews see the full text without running JavaScript:
// keep it free of browser-only APIs during render. The text lives in lib/landingContent.js.

import { useEffect, useState } from 'react'
import '../landing.css'
import { EXAMPLES, FAQ, FEATURES, GOVERNMENT_PRACTICE, GOVERNMENT_ROLES, GOVERNMENT_TOPICS, HERO, PAGE_TITLE, PHOTOS, PHOTO_CREDITS, REPORT_POINTS, STEPS, TECH_ROLES, TECH_STYLES, TRUST } from '../lib/landingContent'

// A landing photo in two sizes; the hero one loads first, the rest only when scrolled near.
function Photo({ photo, sizes, eager = false, className = '' }) {
  const base = `/images/landing/${photo.src}`
  return <img className={className ? `lp-photo ${className}` : 'lp-photo'} src={`${base}-1100.webp`} srcSet={`${base}-640.webp 640w, ${base}-1100.webp 1100w`} sizes={sizes}
    width={photo.width} height={photo.height} alt={photo.alt} loading={eager ? 'eager' : 'lazy'} decoding="async" fetchPriority={eager ? 'high' : undefined} />
}

function ExampleReport() {
  const [track, setTrack] = useState('government')  // civil service first: it is the main focus
  const example = EXAMPLES[track]
  return <figure className="lp-sample" aria-label="Example of a feedback report">
    <div className="lp-sample-tabs" role="tablist" aria-label="Example track">
      {Object.entries(EXAMPLES).map(([key, item]) => <button key={key} type="button" role="tab" aria-selected={track === key} className={track === key ? 'active' : ''} onClick={() => setTrack(key)}>{item.tab}</button>)}
    </div>
    <div className="lp-sample-head"><span className="lp-tag">Example report</span><span>{example.type}</span></div>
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
        <a className="lp-brand" {...link('/')}><span className="brand-mark" aria-hidden="true">IA</span><span>InterviewAI</span></a>
        <nav className="lp-links" aria-label="Page sections">
          <a href="#government">Civil service</a>
          <a href="#tech">Tech jobs</a>
          <a href="#report">The report</a>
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
            <p className="lp-eyebrow">{HERO.eyebrow}</p>
            <h1>{HERO.title}</h1>
            <p className="lp-lead">{HERO.lead}</p>
            <div className="lp-cta">
              <a className="button primary lp-big" {...link('/signup')}>Create your account</a>
              <a className="button secondary lp-big" href="#report">See an example report</a>
            </div>
            <p className="lp-paths"><span>Tracks for</span><a href="#government">CSS / PMS</a><a href="#government">FPSC / PPSC</a><a href="#government">Government posts</a><a href="#tech">Tech jobs</a></p>
          </div>
          <div className="lp-hero-media">
            <Photo photo={PHOTOS.hero} eager sizes="(max-width: 960px) 100vw, 560px" />
            <div className="lp-float lp-float-q" aria-hidden="true">
              <small>Panel follow-up</small>
              <span>{EXAMPLES.government.followUp}</span>
            </div>
          </div>
        </div>
      </section>

      <section className="lp-section" id="report" aria-labelledby="report-title">
        <div className="lp-wrap lp-report-grid">
          <ExampleReport />
          <div>
            <p className="lp-eyebrow">After every session</p>
            <h2 id="report-title">This is what you get back</h2>
            <p className="lp-intro">Not a single number. Every answer is read against what a panel listens for, and the report tells you plainly where it fell short.</p>
            <ul className="lp-points">
              {REPORT_POINTS.map(([title, text]) => <li key={title}><b>{title}</b><span>{text}</span></li>)}
            </ul>
          </div>
        </div>
      </section>

      <section className="lp-section lp-gov" id="government" aria-labelledby="gov-title">
        <div className="lp-wrap">
          <div className="lp-split">
            <div>
              <p className="lp-eyebrow">CSS, PMS, FPSC and PPSC</p>
              <h2 id="gov-title">Panels don’t want memorised paragraphs</h2>
              <p className="lp-intro">They want the article behind your point, the institution responsible, an example from Pakistan, and a calm answer when they push back. That is what these sessions train.</p>
              <a className="button primary lp-big lp-section-cta" {...link('/signup')}>Start a civil service session</a>
            </div>
            <figure className="lp-figure"><Photo photo={PHOTOS.government} sizes="(max-width: 960px) 100vw, 540px" /><figcaption>Pakistan Monument, Islamabad</figcaption></figure>
          </div>
          <div className="lp-gov-roles">
            {GOVERNMENT_ROLES.map(([title, text]) => <article key={title}><h3>{title}</h3><p>{text}</p></article>)}
          </div>
          <div className="lp-gov-grid">
            <div>
              <h3 className="lp-sub-title">Questions you will hear</h3>
              <ul className="lp-topics">
                {GOVERNMENT_TOPICS.map(([topic, question]) => <li key={topic}><b>{topic}</b><span>“{question}”</span></li>)}
              </ul>
            </div>
            <div>
              <h3 className="lp-sub-title">How the practice works</h3>
              <ul className="lp-points">
                {GOVERNMENT_PRACTICE.map(([title, text]) => <li key={title}><b>{title}</b><span>{text}</span></li>)}
              </ul>
            </div>
          </div>
        </div>
      </section>

      <section className="lp-section" id="tech" aria-labelledby="tech-title">
        <div className="lp-wrap lp-split lp-split-reverse">
          <figure className="lp-figure"><Photo photo={PHOTOS.tech} sizes="(max-width: 960px) 100vw, 540px" /></figure>
          <div>
            <p className="lp-eyebrow">Jobs in tech and business</p>
            <h2 id="tech-title">Interviews for the job you are applying to</h2>
            <p className="lp-intro">Fresh graduate or several years in, the questions follow the role you pick and, if you upload it, your CV.</p>
            <h3 className="lp-chip-title">Roles</h3>
            <ul className="lp-chips">{TECH_ROLES.map(r => <li key={r}>{r}</li>)}</ul>
            <h3 className="lp-chip-title">Interview styles</h3>
            <ul className="lp-chips">{TECH_STYLES.map(r => <li key={r}>{r}</li>)}</ul>
            <a className="button secondary lp-big lp-section-cta" {...link('/signup')}>Start a job interview</a>
          </div>
        </div>
      </section>

      <section className="lp-section lp-tint" id="how" aria-labelledby="how-title">
        <div className="lp-wrap lp-split">
          <div>
            <p className="lp-eyebrow">How a session goes</p>
            <h2 id="how-title">One session, and you know where you stand</h2>
            <ol className="lp-steps">
              {STEPS.map(([title, text], i) => <li key={title}><span className="lp-step-no">{String(i + 1).padStart(2, '0')}</span><div><h3>{title}</h3><p>{text}</p></div></li>)}
            </ol>
          </div>
          <figure className="lp-figure"><Photo photo={PHOTOS.study} sizes="(max-width: 960px) 100vw, 540px" /></figure>
        </div>
      </section>

      <section className="lp-section" id="features" aria-labelledby="features-title">
        <div className="lp-wrap">
          <h2 id="features-title" className="lp-h2-small">Also in your account</h2>
          <div className="lp-features">
            {FEATURES.map(([title, text]) => <article key={title}><h3>{title}</h3><p>{text}</p></article>)}
          </div>
        </div>
      </section>

      <section className="lp-section lp-trust" aria-labelledby="trust-title">
        <div className="lp-wrap lp-trust-grid">
          <div><p className="lp-eyebrow">What the score means</p><h2 id="trust-title">Honest about how you are marked</h2></div>
          <ul>{TRUST.map(item => <li key={item}>{item}</li>)}</ul>
        </div>
      </section>

      <section className="lp-section" id="faq" aria-labelledby="faq-title">
        <div className="lp-wrap lp-faq-wrap">
          <h2 id="faq-title" className="lp-h2-small">Questions people ask</h2>
          <div className="lp-faq">
            {FAQ.map(([q, a]) => <details key={q}><summary>{q}</summary><p>{a}</p></details>)}
          </div>
        </div>
      </section>

      <section className="lp-final">
        <div className="lp-wrap">
          <h2>Make the real interview your second one.</h2>
          <p>Get the nervous first attempt out of the way here, not in front of the panel.</p>
          <a className="button lp-big lp-light" {...link('/signup')}>Create your account</a>
        </div>
      </section>
    </main>

    <footer className="lp-footer">
      <div className="lp-wrap lp-footer-grid">
        <div><a className="lp-brand" {...link('/')}><span className="brand-mark" aria-hidden="true">IA</span><span>InterviewAI</span></a><p>Interview practice for candidates across Pakistan.</p></div>
        <nav aria-label="Footer"><a href="#government">CSS / PMS / FPSC / PPSC</a><a href="#tech">Tech jobs</a><a {...link('/login')}>Sign in</a><a {...link('/signup')}>Create account</a><a href="/privacy">Privacy Policy</a><a href="/terms">Terms of Service</a></nav>
      </div>
      <p className="lp-wrap lp-credits">Photos from Pexels by {PHOTO_CREDITS.map(([name, url], i) => <span key={name}>{i ? (i === PHOTO_CREDITS.length - 1 ? ' and ' : ', ') : ''}<a href={url} rel="noopener" target="_blank">{name}</a></span>)}. The people shown are not users of InterviewAI.</p>
    </footer>
  </div>
}
