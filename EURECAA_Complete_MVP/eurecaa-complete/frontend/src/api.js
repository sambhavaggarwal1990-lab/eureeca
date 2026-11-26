
export async function api(path, data, token = '') {
  const options = {
    method: data === undefined ? 'GET' : 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
  }

  if (token) {
    options.headers.Authorization = `Bearer ${token}`
  }

  if (data !== undefined) {
    options.body = JSON.stringify(data)
  }

  const response = await fetch(`/api/${path}`, options)
  const result = await response.json()

  if (!response.ok) {
    throw new Error(result.error || 'Something went wrong')
  }

  return result
}
