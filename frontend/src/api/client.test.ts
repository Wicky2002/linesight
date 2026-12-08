import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiOrMock, setDevUser, setTokenGetter, shouldUseMock } from './client'

afterEach(() => {
  vi.unstubAllGlobals()
  setTokenGetter(null)
})

describe('shouldUseMock', () => {
  it('falls back when the endpoint is missing or the backend is down', () => {
    expect(shouldUseMock(new ApiError(404, 'Not Found'))).toBe(true)
    expect(shouldUseMock(new ApiError(502, 'Bad Gateway'))).toBe(true)
    expect(shouldUseMock(new ApiError(500, 'Internal Server Error'))).toBe(true)
    expect(shouldUseMock(new TypeError('Failed to fetch'))).toBe(true)
  })

  it('does not hide real errors', () => {
    expect(shouldUseMock(new ApiError(401, 'Unauthorized'))).toBe(false)
    expect(shouldUseMock(new ApiError(422, 'bad input'))).toBe(false)
    expect(shouldUseMock(new ApiError(503, 'Gemini quota exceeded', true))).toBe(false)
    expect(shouldUseMock(new ApiError(404, 'Style ST-9 not found', true))).toBe(false)
  })
})

describe('apiOrMock', () => {
  it('returns API data and sends the auth token', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: 1 }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    setTokenGetter(async () => 'tok')
    const r = await apiOrMock('/x', {}, () => ({ ok: 0 }))
    expect(r).toEqual({ data: { ok: 1 }, source: 'api' })
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1]
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer tok')
  })

  it('uses the sample when the endpoint 404s', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404, statusText: 'Not Found' })))
    const r = await apiOrMock('/x', {}, () => ({ ok: 0 }))
    expect(r).toEqual({ data: { ok: 0 }, source: 'mock' })
  })

  it('uses the sample when FastAPI has no such route', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 })))
    expect((await apiOrMock('/x', {}, () => ({ ok: 0 }))).source).toBe('mock')
  })

  it('shows backend errors with {detail: {message}}', async () => {
    const body = JSON.stringify({ detail: { message: 'This needs one of these roles: manager.' } })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 403 })))
    await expect(apiOrMock('/x', {}, () => ({ ok: 0 }))).rejects.toThrow('This needs one of these roles: manager.')
  })

  it('keeps the raw detail for screens that need more than the message', async () => {
    const body = JSON.stringify({ detail: { message: "LineSight can't do part of this request.", unsupported: ['Ranking workers'] } })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 422 })))
    const err = await apiOrMock('/x', {}, () => ({})).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).detail).toEqual({ message: "LineSight can't do part of this request.", unsupported: ['Ranking workers'] })
  })

  it('does not hide a Gemini outage behind sample data', async () => {
    const body = JSON.stringify({ detail: { message: 'Gemini is busy' } })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 503 })))
    await expect(apiOrMock('/x', {}, () => ({ ok: 0 }))).rejects.toThrow('Gemini is busy')
  })

  it('sends X-Dev-User for demo login when there is no token', async () => {
    const fetchMock = vi.fn(async () => new Response('{}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    setDevUser('u-manager')
    await apiOrMock('/x', {}, () => ({}))
    setDevUser(null)
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1]
    expect(new Headers(init.headers).get('X-Dev-User')).toBe('u-manager')
  })
})
