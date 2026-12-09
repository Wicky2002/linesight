/**
 * API client for the FastAPI backend (proxied at /api by Vite).
 *
 * Screens are built before their endpoints exist, so `apiOrMock` falls back to a
 * sample response from docs/api-examples/ when the endpoint is missing or the
 * backend is down. The screen shows a "Sample data" badge when that happens.
 *
 * VITE_USE_MOCKS: "auto" (default) = fall back when needed, "always", "never".
 */

export type Source = 'api' | 'mock'
export type Result<T> = { data: T; source: Source }

export class ApiError extends Error {
  readonly status: number
  /** true when the backend sent its own `detail`: the route exists and is telling us something */
  readonly fromBackend: boolean
  /** the raw `detail`, e.g. `{message, unsupported}` from the workflow builder */
  readonly detail: unknown
  constructor(status: number, message: string, fromBackend = false, detail: unknown = null) {
    super(message)
    this.status = status
    this.fromBackend = fromBackend
    this.detail = detail
  }
}

type TokenGetter = () => Promise<string | null>
let getToken: TokenGetter | null = null

/** Called by AuthProvider so every request carries the Firebase ID token. */
export function setTokenGetter(fn: TokenGetter | null): void {
  getToken = fn
}

let devUser: string | null = null

/** Demo login: sent as X-Dev-User, which the backend accepts only with AUTH_MODE=dev. */
export function setDevUser(id: string | null): void {
  devUser = id
}

/** FastAPI errors: `{detail: "text"}`, `{detail: {message}}` (our routers) or `{detail: [validation errors]}`. */
export function detailMessage(detail: unknown): string | null {
  if (!detail) return null
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg ?? ''}`).join('; ')
  }
  if (typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') return detail.message
  return JSON.stringify(detail)
}

// /api: Vite's proxy locally, a Firebase Hosting rewrite to Cloud Run in production.
// VITE_API_BASE = the Cloud Run URL to skip Hosting (no 60 s limit, for long time-study videos).
const BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') || '/api'

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = getToken ? await getToken() : null
  if (token) headers.set('Authorization', `Bearer ${token}`)
  else if (devUser) headers.set('X-Dev-User', devUser)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(`${BASE}${path}`, { ...init, headers })
  if (!res.ok) {
    let message: string | null = null
    let detail: unknown = null
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail ?? null
      message = detailMessage(detail)
    } catch {
      /* not JSON: proxy error page or similar */
    }
    // FastAPI's own "Not Found" for an unknown route is not a backend message.
    const fromBackend = Boolean(message) && !(res.status === 404 && message === 'Not Found')
    throw new ApiError(res.status, message || res.statusText || `HTTP ${res.status}`, fromBackend, detail)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** Status codes that can mean "this endpoint isn't there yet / backend not reachable". */
const MISSING = new Set([404, 405, 500, 501, 502, 503, 504])

/**
 * Use sample data only when the route doesn't exist or the backend is down.
 * If the backend answered with its own message (e.g. 503 "Gemini quota exceeded",
 * 404 "Style ST-9 not found"), show that error instead.
 */
export function shouldUseMock(err: unknown): boolean {
  if (err instanceof ApiError) return !err.fromBackend && MISSING.has(err.status)
  return err instanceof TypeError // network error
}

export function mockMode(): 'auto' | 'always' | 'never' {
  const v = import.meta.env.VITE_USE_MOCKS
  return v === 'always' || v === 'never' ? v : 'auto'
}

export async function apiOrMock<T>(path: string, init: RequestInit, mock: () => T | Promise<T>): Promise<Result<T>> {
  const mode = mockMode()
  if (mode === 'always') return { data: await mock(), source: 'mock' }
  try {
    return { data: await apiFetch<T>(path, init), source: 'api' }
  } catch (err) {
    if (mode === 'auto' && shouldUseMock(err)) {
      console.info(`[api] ${init.method ?? 'GET'} ${path} not available, using sample data`)
      return { data: await mock(), source: 'mock' }
    }
    throw err
  }
}

export const json = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) })

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return `${err.message} (HTTP ${err.status})`
  return err instanceof Error ? err.message : String(err)
}
