export const API = '/api'
const TOKEN_KEY = 'interviewai.token'

export const readToken = () => localStorage.getItem(TOKEN_KEY) || ''
export const saveToken = token => localStorage.setItem(TOKEN_KEY, token)
export const clearToken = () => localStorage.removeItem(TOKEN_KEY)

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status }
}

export const request = async (path, options = {}) => {
  const headers = new Headers(options.headers || {})
  if (readToken()) headers.set('Authorization', `Bearer ${readToken()}`)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (options.progressId) headers.set('X-Progress-Id', options.progressId)
  const { progressId: _progressId, ...fetchOptions } = options
  const response = await fetch(`${API}${path}`, { ...fetchOptions, headers })
  const payload = response.status === 204 ? null : await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail) ? payload.detail.map(item => item.msg).join('; ') : payload?.detail
    throw new ApiError(detail || payload?.message || `Request failed (${response.status})`, response.status)
  }
  return payload
}

/** Download a protected file: the bearer token cannot ride on a plain link. */
export const downloadFile = async (path, filename) => {
  const response = await fetch(`${API}${path}`, { headers: { Authorization: `Bearer ${readToken()}` } })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    throw new ApiError(payload.detail || `Download failed (${response.status})`, response.status)
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url; link.download = filename; link.click()
  URL.revokeObjectURL(url)
}

export const fmtDate = value => value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—'
// 'in_progress' -> 'In progress': statuses from the API shown as words.
export const statusLabel = status => { const text = String(status || '').replace(/_/g, ' '); return text.charAt(0).toUpperCase() + text.slice(1) }
// 'Dec 13' from '2026-12-13' (a date without a time, read as a calendar day, not UTC midnight).
export const shortDay = iso => { const [y, m, d] = String(iso || '').split('-').map(Number); return y && m && d ? new Date(y, m - 1, d).toLocaleDateString([], { month: 'short', day: 'numeric' }) : '' }
export const scoreColor = score => score >= 75 ? 'good' : score >= 55 ? 'mid' : 'low'

/** Value for <input type="datetime-local"> in the user's own timezone (toISOString would give UTC). */
export const localDateTimeInput = (date = new Date(Date.now() + 60000)) => {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 16)
}
