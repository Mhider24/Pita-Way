/** Calls to the app's backend. The session cookie is sent automatically; the server checks every request. */

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

let activeEnterprise: string | null = null
let sessionUser: string | null = null

/** Fired when the shared session cookie belongs to a different account than this tab shows. */
export const SESSION_CHANGED_EVENT = 'pw:session-changed'

/** The account this tab shows; the server refuses requests if the session cookie now belongs to someone else. */
export function setApiUser(id: string | null) {
  sessionUser = id
}
export const apiUser = () => sessionUser

/** The enterprise sent with every request; the server rejects enterprises the account isn't assigned to. */
export function setApiEnterprise(id: string | null) {
  activeEnterprise = id
}

export async function api<T>(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const headers: Record<string, string> = { 'X-Requested-With': 'pita-way' }
  if (activeEnterprise) headers['X-Enterprise'] = activeEnterprise
  if (sessionUser) headers['X-Session-User'] = sessionUser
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
    if (response.status === 409 && sessionUser && message.includes('another tab')) window.dispatchEvent(new Event(SESSION_CHANGED_EVENT))
    throw new ApiError(response.status, message)
  }
  return response.json() as Promise<T>
}
