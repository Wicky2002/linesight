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
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type TokenGetter = () => Promise<string | null>
let getToken: TokenGetter | null = null

/** Called by AuthProvider so every request carries the Firebase ID token. */
export function setTokenGetter(fn: TokenGetter | null): void {
  getToken = fn
}

const BASE = '/api'

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = getToken ? await getToken() : null
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(`${BASE}${path}`, { ...init, headers })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (body.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail || `HTTP ${res.status}`)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** Status codes that mean "this endpoint isn't there yet / backend not reachable". */
const MISSING = new Set([404, 405, 501, 502, 503, 504])

export function shouldUseMock(err: unknown): boolean {
  if (err instanceof ApiError) return MISSING.has(err.status) || err.status === 500 && err.message === 'Internal Server Error'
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
