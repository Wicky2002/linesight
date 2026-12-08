import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiOrMock, setTokenGetter, shouldUseMock } from './client'

afterEach(() => {
  vi.unstubAllGlobals()
  setTokenGetter(null)
})

describe('shouldUseMock', () => {
  it('falls back when the endpoint is missing or the backend is down', () => {
    expect(shouldUseMock(new ApiError(404, 'Not Found'))).toBe(true)
    expect(shouldUseMock(new ApiError(502, 'Bad Gateway'))).toBe(true)
    expect(shouldUseMock(new TypeError('Failed to fetch'))).toBe(true)
  })

  it('does not hide real errors', () => {
    expect(shouldUseMock(new ApiError(401, 'Unauthorized'))).toBe(false)
    expect(shouldUseMock(new ApiError(422, 'bad input'))).toBe(false)
    expect(shouldUseMock(new ApiError(500, 'Gemini quota exceeded'))).toBe(false)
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

  it('throws on a 403', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'Managers only' }), { status: 403 })))
    await expect(apiOrMock('/x', {}, () => ({ ok: 0 }))).rejects.toThrow('Managers only')
  })
})
