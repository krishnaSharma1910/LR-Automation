/**
 * =========================================================
 * API client
 *
 * One place where an HTTP call is made. Everything else in
 * the app goes through `api` / `apiDownload`, so the token,
 * the 401 handling and the error shape are decided once.
 *
 * The token lives in localStorage and travels in the
 * Authorization header only - never in a URL, where it would
 * end up in browser history, referrer headers and server
 * access logs.
 * =========================================================
 */

const TOKEN_KEY = 'lr_token'
const EMAIL_KEY = 'lr_email'
const ROLES_KEY = 'lr_roles'

/**
 * Where the API lives. Empty string (the default, unset) means
 * "this same origin" - true when the backend serves this app's own
 * static build, which is the normal local/single-host setup. Set
 * VITE_API_BASE_URL at build time (a Vercel project env var, most
 * likely) when the frontend and backend are deployed as two
 * separate origins - no trailing slash, e.g.
 * "https://api.example.com". Read once at module load, not per
 * request: it's a build-time value, never something that changes
 * while the app is running.
 */
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

/** Prefixes a path with the configured API origin - use for every
 * fetch, including the two (login, apiDownload) that don't go
 * through `api()` itself. */
export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`
}

/**
 * localStorage throws outright in some privacy modes rather
 * than failing quietly, so every access is guarded. A browser
 * that refuses to store the token still works - the session
 * just ends when the tab closes.
 */
function readStored(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function writeStored(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* private mode - fall back to in-memory only */
  }
}

function clearStored(key: string): void {
  try {
    localStorage.removeItem(key)
  } catch {
    /* nothing stored to clear */
  }
}

function readStoredRoles(): string[] {
  try {
    const raw = readStored(ROLES_KEY)
    return raw ? (JSON.parse(raw) as string[]) : []
  } catch {
    return []
  }
}

/**
 * Mirrors localStorage so a private-mode browser still holds a
 * working session for the life of the tab.
 */
let memoryToken: string | null = readStored(TOKEN_KEY)
let memoryEmail: string | null = readStored(EMAIL_KEY)
let memoryRoles: string[] = readStoredRoles()

export function getToken(): string | null {
  return memoryToken
}

export function getStoredEmail(): string | null {
  return memoryEmail
}

/** Stored alongside the token so a page reload knows which nav
 * items/pages to show before the /auth/me round trip resolves. */
export function getStoredRoles(): string[] {
  return memoryRoles
}

export function setSession(token: string, email: string, roles: string[]): void {
  memoryToken = token
  memoryEmail = email
  memoryRoles = roles
  writeStored(TOKEN_KEY, token)
  writeStored(EMAIL_KEY, email)
  writeStored(ROLES_KEY, JSON.stringify(roles))
}

export function clearSession(): void {
  memoryToken = null
  memoryEmail = null
  memoryRoles = []
  clearStored(TOKEN_KEY)
  clearStored(EMAIL_KEY)
  clearStored(ROLES_KEY)
}

/**
 * Raised for any non-2xx response. Carries the status so
 * callers can branch on it - 409 means "invalid transition" on
 * the reconciliation routes, and 404 means the row is gone,
 * which are different problems needing different messages.
 */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

/**
 * Called when the server rejects our token. Registered by the
 * auth provider rather than imported, so this module does not
 * have to know React exists.
 */
type UnauthorizedHandler = (message: string) => void
let onUnauthorized: UnauthorizedHandler | null = null

export function setUnauthorizedHandler(handler: UnauthorizedHandler): void {
  onUnauthorized = handler
}

/**
 * FastAPI puts the human-readable reason in `detail`, which is
 * a string for HTTPException and an array of field errors for a
 * validation failure. Flatten both into one sentence.
 */
async function extractError(response: Response): Promise<string> {
  try {
    const body = await response.json()
    const detail = body?.detail

    if (typeof detail === 'string') return detail

    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => {
          const field = Array.isArray(item?.loc) ? item.loc.at(-1) : null
          return field ? `${field}: ${item.msg}` : item?.msg
        })
        .filter(Boolean)
      if (parts.length) return parts.join('; ')
    }

    if (detail) return JSON.stringify(detail)
  } catch {
    /* not JSON - fall through to the status text */
  }

  return response.statusText || `Request failed (${response.status})`
}

export interface ApiOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
}

/**
 * Performs an authenticated request and returns the parsed JSON.
 *
 * A 401 means the token is gone or expired, which is not
 * something an individual caller can do anything about - it is
 * handled centrally by ending the session, and the thrown error
 * exists only to stop the caller continuing.
 */
export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { body, headers, ...rest } = options

  const requestHeaders = new Headers(headers)
  const token = getToken()
  if (token) requestHeaders.set('Authorization', `Bearer ${token}`)

  let payload: BodyInit | undefined

  if (body instanceof FormData) {
    // Deliberately no Content-Type: the browser has to set it
    // itself so it can include the multipart boundary.
    payload = body
  } else if (body !== undefined) {
    requestHeaders.set('Content-Type', 'application/json')
    payload = JSON.stringify(body)
  }

  const response = await fetch(apiUrl(path), { ...rest, headers: requestHeaders, body: payload })

  if (response.status === 401) {
    onUnauthorized?.('Your session expired - please sign in again.')
    throw new ApiError(401, 'Not authenticated')
  }

  if (!response.ok) {
    throw new ApiError(response.status, await extractError(response))
  }

  if (response.status === 204) return undefined as T

  const contentType = response.headers.get('content-type') ?? ''
  if (contentType.includes('application/json')) {
    return (await response.json()) as T
  }

  return undefined as T
}

/**
 * Builds a query string, dropping empty values so a cleared
 * filter disappears from the URL instead of being sent as an
 * empty string the backend would then try to match on.
 */
export function query(
  params: Record<string, string | number | boolean | null | undefined>,
): string {
  const search = new URLSearchParams()

  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === '') continue
    search.set(key, String(value))
  }

  const serialised = search.toString()
  return serialised ? `?${serialised}` : ''
}

/**
 * Downloads a file from an authenticated route.
 *
 * These cannot be a plain <a href> - the endpoint needs the
 * Bearer header, and an anchor cannot send one. So the bytes
 * are fetched, wrapped in an object URL, and handed to a
 * synthetic click.
 */
export async function apiDownload(path: string, filename: string): Promise<void> {
  const headers = new Headers()
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(apiUrl(path), { headers })

  if (response.status === 401) {
    onUnauthorized?.('Your session expired - please sign in again.')
    throw new ApiError(401, 'Not authenticated')
  }

  if (!response.ok) {
    throw new ApiError(response.status, await extractError(response))
  }

  const blob = await response.blob()
  const url = URL.createObjectURL(blob)

  try {
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = filename
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
  } finally {
    // Revoking too early cancels the download in some browsers,
    // so give the click a turn of the event loop to start it.
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}
