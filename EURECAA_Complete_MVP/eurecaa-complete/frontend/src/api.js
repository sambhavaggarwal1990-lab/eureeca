const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

/** Backward-compatible JSON helper. Existing calls api('classes', data, token) continue to work.
 * Pass { method, body, query, headers } as the second argument for PATCH/DELETE/query APIs.
 */
export async function api(path, data, token = '') {
  const options = {
    method: data === undefined ? 'GET' : 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
  const isOptions = data && typeof data === 'object' &&
    ('method' in data || 'body' in data || 'query' in data || 'headers' in data)
  const config = isOptions ? data : { method: data === undefined ? 'GET' : 'POST', body: data }
  const method = (config.method || (config.body === undefined ? 'GET' : 'POST')).toUpperCase()
  const query = config.query ? `?${new URLSearchParams(config.query).toString()}` : ''
  const headers = { ...(config.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(config.headers || {}) }
  if (token) headers.Authorization = `Bearer ${token}`
  const options = { method, headers }
  if (config.body !== undefined && !['GET', 'HEAD'].includes(method)) {
    options.body = config.body instanceof FormData ? config.body : JSON.stringify(config.body)
  }

  if (token) {
    options.headers.Authorization = `Bearer ${token}`
  }

  if (data !== undefined) {
    options.body = JSON.stringify(data)
  }

  const response = await fetch(`/api/${path}`, options)
  const result = await response.json()

  const response = await fetch(`${API_BASE}/api/${path}${query}`, options)
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(result.error || 'Something went wrong')
    const detail = result.detail || result.error || result.message
    const message = typeof detail === 'string' ? detail :
      Array.isArray(detail) ? detail.map(item => item.msg).join(', ') : 'Something went wrong'
    throw new Error(message)
  }

  return result
}

export async function apiV1(path, options = {}, token = '') {
  return api(`v1/${path.replace(/^\//, '')}`, options, token)
}
