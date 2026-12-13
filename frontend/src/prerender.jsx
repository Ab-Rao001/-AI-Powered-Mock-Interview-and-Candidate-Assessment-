// Build-time entry: renders the landing page to HTML for scripts/prerender.mjs (search engines, link previews).
import { renderToString } from 'react-dom/server'
import LandingPage from './pages/LandingPage'
import { BRAND, FAQ, PAGE_TITLE } from './lib/landingContent'

export const brand = BRAND
export const faq = FAQ
export const title = PAGE_TITLE
export const render = () => renderToString(<LandingPage isStatic />)
