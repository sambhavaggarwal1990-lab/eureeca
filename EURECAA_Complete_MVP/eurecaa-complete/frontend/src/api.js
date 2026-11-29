const API_BASE_URL = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
const API_PREFIX = '/api/v1'

const ROUTES = {
  me: 'auth/me',
  signup: 'auth/register',
  login: 'auth/login',
  logout: 'auth/logout',
  dashboard: 'dashboard/student',
}

export async function api(path, data, token = '') {
  const cleanPath = String(ROUTES[path] || path).replace(/^\/+/, '')
  const options = {
    method: data === undefined ? 'GET' : 'POST',
    headers: { Accept: 'application/json' },
  }

  if (token) options.headers.Authorization = \`Bearer \${token}\`

  if (data !== undefined) {
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(data)
  }

  let response
  try {
    response = await fetch(\`\${API_BASE_URL}\${API_PREFIX}/\${cleanPath}\`, options)
  } catch {
    throw new Error('Cannot reach EURECAA API. Check the backend URL and CORS configuration.')
  }

  const contentType = response.headers.get('content-type') || ''
  const result = contentType.includes('application/json')
    ? await response.json()
    : { error: await response.text() }

  if (!response.ok) {
    throw new Error(result.error || result.detail || \`API request failed (\${response.status})\`)
  }

  if (path === 'me') return { user: result }
  if (path === 'classes') return { classes: result.items || [] }

  return result
}
