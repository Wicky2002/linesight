// @vitest-environment jsdom
import { cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// The API client is mocked: no network. useCatalog caches its promises at module level,
// so every test re-imports it fresh after setting up the mock.
const listLines = vi.fn()
const listStyles = vi.fn()

beforeEach(() => {
  vi.resetModules()
  listLines.mockReset()
  listStyles.mockReset()
  vi.doMock('../modules/production', () => ({ listLines, listStyles }))
})

afterEach(() => {
  cleanup()
  vi.doUnmock('../modules/production')
})

const LINES = [
  { id: 'L1', name: 'Line 1' },
  { id: 'L3', name: 'Line 3 (night)' },
]
const STYLES = [
  { id: 'ST-1042', name: "Men's pique polo" },
  { id: 'ST-2001', name: "Ladies' crew-neck tee" },
]

async function catalog() {
  return import('./useCatalog')
}

async function pickers() {
  return import('./pickers')
}

describe('useLines / useStyles', () => {
  it('return the data from the API', async () => {
    listLines.mockResolvedValue(LINES)
    listStyles.mockResolvedValue(STYLES)
    const { useLines, useStyles } = await catalog()
    const lines = renderHook(() => useLines())
    const styles = renderHook(() => useStyles())
    await waitFor(() => expect(lines.result.current).toEqual(LINES))
    await waitFor(() => expect(styles.result.current).toEqual(STYLES))
  })

  it('fall back to L1/L2 and ST-1042 when the call fails', async () => {
    listLines.mockRejectedValue(new Error('offline'))
    listStyles.mockRejectedValue(new Error('offline'))
    const { useLines, useStyles } = await catalog()
    const lines = renderHook(() => useLines())
    const styles = renderHook(() => useStyles())
    // Wait for the failed calls to settle, then the fallback must still be there.
    await waitFor(() => expect(listLines).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(lines.result.current.map((l) => l.id)).toEqual(['L1', 'L2'])
    expect(styles.result.current.map((s) => s.id)).toEqual(['ST-1042'])
  })

  it('fall back when the API returns an empty list', async () => {
    listLines.mockResolvedValue([])
    const { useLines } = await catalog()
    const lines = renderHook(() => useLines())
    await waitFor(() => expect(listLines).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(lines.result.current.map((l) => l.id)).toEqual(['L1', 'L2'])
  })

  it('call the API once for many components (the promise is cached)', async () => {
    listLines.mockResolvedValue(LINES)
    listStyles.mockResolvedValue(STYLES)
    const { useLines, useStyles } = await catalog()
    const a = renderHook(() => useLines())
    const b = renderHook(() => useLines())
    renderHook(() => useStyles())
    renderHook(() => useStyles())
    await waitFor(() => expect(a.result.current).toEqual(LINES))
    await waitFor(() => expect(b.result.current).toEqual(LINES))
    expect(listLines).toHaveBeenCalledTimes(1)
    expect(listStyles).toHaveBeenCalledTimes(1)
  })
})

describe('useLineName', () => {
  it('maps a known id to its name and leaves an unknown id as it is', async () => {
    listLines.mockResolvedValue(LINES)
    const { useLineName } = await catalog()
    const { result } = renderHook(() => useLineName())
    await waitFor(() => expect(result.current('L3')).toBe('Line 3 (night)'))
    expect(result.current('L1')).toBe('Line 1')
    expect(result.current('L9')).toBe('L9')
  })
})

describe('LineSelect', () => {
  it('renders the lines, shows the selected one and reports changes', async () => {
    listLines.mockResolvedValue(LINES)
    const { LineSelect } = await pickers()
    const onChange = vi.fn()
    render(<LineSelect value="L3" onChange={onChange} />)
    await screen.findByRole('option', { name: 'Line 3 (night)' })
    const select = screen.getByRole('combobox') as HTMLSelectElement
    expect([...select.options].map((o) => o.textContent)).toEqual(['Line 1', 'Line 3 (night)'])
    expect(select.value).toBe('L3')
    fireEvent.change(select, { target: { value: 'L1' } })
    expect(onChange).toHaveBeenCalledWith('L1')
  })
})

describe('StyleSelect', () => {
  it('renders the styles, shows the selected one and reports changes', async () => {
    listStyles.mockResolvedValue(STYLES)
    const { StyleSelect } = await pickers()
    const onChange = vi.fn()
    render(<StyleSelect value="ST-2001" onChange={onChange} />)
    await screen.findByRole('option', { name: "ST-2001 · Ladies' crew-neck tee" })
    const select = screen.getByRole('combobox') as HTMLSelectElement
    expect([...select.options].map((o) => o.value)).toEqual(['ST-1042', 'ST-2001'])
    expect(select.value).toBe('ST-2001')
    fireEvent.change(select, { target: { value: 'ST-1042' } })
    expect(onChange).toHaveBeenCalledWith('ST-1042')
  })

  it('keeps a style that is not in the list, so the value is not lost', async () => {
    listStyles.mockResolvedValue(STYLES)
    const { StyleSelect } = await pickers()
    render(<StyleSelect value="ST-9999" onChange={() => {}} />)
    await screen.findByRole('option', { name: "ST-2001 · Ladies' crew-neck tee" })
    const select = screen.getByRole('combobox') as HTMLSelectElement
    expect(select.options[0].value).toBe('ST-9999')
    expect(select.value).toBe('ST-9999')
  })
})
