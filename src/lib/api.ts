/** Calls to the app's backend. The session cookie is sent automatically; the server checks every request. */

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

let activeEnterprise: string | null = null

/** The enterprise sent with every request; the server rejects enterprises the account isn't assigned to. */
export function setApiEnterprise(id: string | null) {
  activeEnterprise = id
}

export async function api<T>(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const headers: Record<string, string> = { 'X-Requested-With': 'pita-way' }
  if (activeEnterprise) headers['X-Enterprise'] = activeEnterprise
  if (init.body !== undefined) headers['Content-Type'] = 'application/json'
  let response: Response
  try {
    response = await fetch(path, {
      method: init.method ?? 'GET',
      headers,
      credentials: 'same-origin',
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: init.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'Check that the app server is running.')
  }
  if (!response.ok) {
    let message = 'Something went wrong. Try again.'
    try {
      const data = await response.json()
      if (typeof data?.detail === 'string') message = data.detail
    } catch { /* not JSON */ }
    throw new ApiError(response.status, message)
  }
  return response.json() as Promise<T>
}
