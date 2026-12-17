
const API_BASE = (
  import.meta.env.VITE_API_BASE_URL ||
  import.meta.env.VITE_API_URL ||
  ''
).replace(/\/$/, '')

/**
 * Backward-compatible API helper.
 * Supports normal JSON requests and FormData uploads.
 */
export async function api(path, data, token = '') {
  const isOptions = data && typeof data === 'object' &&
    ('method' in data || 'body' in data || 'query' in data || 'headers' in data)

  const config = isOptions
    ? data
    : { method: data === undefined ? 'GET' : 'POST', body: data }

  const method = (
    config.method ||
    (config.body === undefined ? 'GET' : 'POST')
  ).toUpperCase()

  const query = config.query
    ? `?${new URLSearchParams(config.query).toString()}`
    : ''

  const headers = {
    Accept: 'application/json',
    ...(config.body instanceof FormData
      ? {}
      : { 'Content-Type': 'application/json' }),
    ...(config.headers || {}),
  }

  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const options = { method, headers }

  if (config.body !== undefined && !['GET', 'HEAD'].includes(method)) {
    options.body = config.body instanceof FormData
      ? config.body
      : JSON.stringify(config.body)
  }

  const response = await fetch(`${API_BASE}/api/${path}${query}`, options)
  const result = await response.json().catch(() => ({}))

  if (!response.ok) {
    const detail = result.detail || result.error || result.message

    const message = typeof detail === 'string'
      ? detail
      : Array.isArray(detail)
        ? detail.map(item => item.msg).join(', ')
        : 'Something went wrong'

    throw new Error(message)
  }

  return result
}

export async function apiV1(path, options = {}, token = '') {
  return api(`v1/${path.replace(/^\//, '')}`, options, token)
}

/** Fetch a private file (needs the login token, so a plain link will not work). */
export async function apiFile(path, token) {
  const response = await fetch(`${API_BASE}/api/${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!response.ok) {
    const result = await response.json().catch(() => ({}))
    throw new Error(result.detail || 'Could not open the document')
  }
  return response.blob()
}
