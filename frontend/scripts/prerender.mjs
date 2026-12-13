// After `vite build`: puts the landing page's HTML into dist/index.html (served at "/") so search engines and link
// previews read real content, and keeps the plain app shell as dist/app.html for every other address (nginx falls
// back to it). With PUBLIC_APP_URL set to the site's https address, also writes the canonical link, social preview
// tags, structured data and sitemap.xml, which all need the full address.
import { readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const dist = join(root, 'dist')
const ssr = join(root, 'dist-ssr')
const { render, brand, faq, title: pageTitle } = await import(pathToFileURL(join(ssr, 'prerender.js')).href)

const shell = readFileSync(join(dist, 'index.html'), 'utf8')
if (!shell.includes('<div id="root"></div>')) throw new Error('dist/index.html has no empty root element to fill')
writeFileSync(join(dist, 'app.html'), shell)

const site = (process.env.PUBLIC_APP_URL || '').trim().replace(/\/+$/, '')
const deployed = /^https:\/\//.test(site) && !/localhost|127\.0\.0\.1/.test(site)
const escape = text => text.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;')
const meta = text => shell.match(new RegExp(`<meta name="${text}" content="([^"]*)"`))?.[1] || ''
let head = ''  // the hero photo's preload comes from React itself (its <img> has fetchPriority="high")
if (deployed) {
  const title = pageTitle || brand
  const description = meta('description')
  const data = [
    { '@context': 'https://schema.org', '@type': 'WebApplication', name: brand, url: `${site}/`, description,
      applicationCategory: 'EducationalApplication', operatingSystem: 'Any (web browser)', inLanguage: 'en',
      image: `${site}/images/og-image.jpg`, audience: { '@type': 'Audience', audienceType: 'CSS, PMS, FPSC and PPSC candidates and job seekers in Pakistan' } },
    { '@context': 'https://schema.org', '@type': 'Organization', name: brand, url: `${site}/`, logo: `${site}/icons/icon-512.png` },
    { '@context': 'https://schema.org', '@type': 'FAQPage',
      mainEntity: faq.map(([question, answer]) => ({ '@type': 'Question', name: question, acceptedAnswer: { '@type': 'Answer', text: answer } })) },
  ]
  head += [
    `<link rel="canonical" href="${site}/" />`,
    `<meta property="og:url" content="${site}/" />`,
    `<meta property="og:image" content="${site}/images/og-image.jpg" />`,
    `<meta name="twitter:image" content="${site}/images/og-image.jpg" />`,
    `<meta property="og:title" content="${escape(title)}" />`,
    ...data.map(item => `<script type="application/ld+json">${JSON.stringify(item).replace(/</g, '\\u003c')}</script>`),
  ].map(line => `    ${line}\n`).join('')
  const pages = ['/', '/privacy', '/terms', '/signup']
  writeFileSync(join(dist, 'sitemap.xml'), '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + pages.map(path => `  <url><loc>${site}${path}</loc>${path === '/' ? `<lastmod>${new Date().toISOString().slice(0, 10)}</lastmod>` : ''}</url>\n`).join('') + '</urlset>\n')
  writeFileSync(join(dist, 'robots.txt'), readFileSync(join(dist, 'robots.txt'), 'utf8').trimEnd() + `\n\nSitemap: ${site}/sitemap.xml\n`)
}

const page = shell.replace('</head>', `${head}  </head>`).replace('<div id="root"></div>', `<div id="root">${render()}</div>`)
writeFileSync(join(dist, 'index.html'), page)
rmSync(ssr, { recursive: true, force: true })
console.log(`prerender: landing page written to dist/index.html (${Math.round(page.length / 1024)} KB), app shell to dist/app.html`
  + (deployed ? `; canonical, social tags, structured data and sitemap for ${site}` : '; set PUBLIC_APP_URL=https://… for the canonical link and sitemap'))
