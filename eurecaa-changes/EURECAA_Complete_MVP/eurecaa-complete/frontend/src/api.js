// EURECAA API client. Base: VITE_API_URL (production, e.g. the Render backend) or same-origin /api/v1
// (the Vite dev server proxies /api to the FastAPI backend).
const ORIGIN = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
const BASE = `${ORIGIN}/api/v1`
const TOKEN_KEY = 'eurecaa_token'

// Absolute URL for a file the API serves (e.g. a class attachment: "/api/v1/classes/<id>/media/<id>").
export function assetUrl(path) {
  return path ? `${ORIGIN}${path}` : ''
}

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

export function setToken(token) {
  try {
    localStorage.setItem(TOKEN_KEY, token)
  } catch {
    /* storage unavailable: session lasts until reload */
  }
}

export function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* ignore */
  }
}

let unauthorizedHandler = null
export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn
}

export class ApiError extends Error {
  constructor(message, status, code, details) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

export function qs(params = {}) {
  const sp = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== 'all') sp.set(k, v)
  })
  const s = sp.toString()
  return s ? `?${s}` : ''
}

async function request(method, path, { body, form, blob } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (form) {
    payload = form // multipart: the browser sets the boundary
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(`${BASE}${path}`, { method, headers, body: payload })
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection and try again.', 0, 'network')
  }

  if (blob && response.ok) return response.blob()

  let data = null
  try {
    data = await response.json()
  } catch {
    /* non-JSON body */
  }

  if (!response.ok) {
    const message =
      (data && (data.error || (typeof data.detail === 'string' ? data.detail : null))) ||
      `Request failed (${response.status})`
    // An expired/revoked session: drop it and send the user to sign in.
    // (A wrong password also returns 401 but carries no token, so it is not treated as a session loss.)
    if (response.status === 401 && token && data?.code !== 'invalid_credentials') {
      clearToken()
      if (unauthorizedHandler) unauthorizedHandler(message)
    }
    throw new ApiError(message, response.status, data?.code, data?.details)
  }
  return data
}

export const api = {
  get: (path, params) => request('GET', path + qs(params)),
  post: (path, body = {}) => request('POST', path, { body }),
  patch: (path, body = {}) => request('PATCH', path, { body }),
  put: (path, body = {}) => request('PUT', path, { body }),
  del: (path) => request('DELETE', path),
  upload: (path, formData) => request('POST', path, { form: formData }),
  blob: (path) => request('GET', path, { blob: true }),
}
