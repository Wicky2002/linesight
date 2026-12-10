import { describe, expect, it } from 'vitest'
import { fileSize, pct } from './helpers'

describe('helpers', () => {
  it('formats percentages with default and custom decimal digits', () => {
    expect(pct(0.5)).toBe('50.0%')
    expect(pct(0.1234)).toBe('12.3%')
    expect(pct(0.1234, 2)).toBe('12.34%')
    expect(pct(1, 0)).toBe('100%')
  })

  it('formats 0 and large percentages', () => {
    expect(pct(0)).toBe('0.0%')
    expect(pct(0, 0)).toBe('0%')
    expect(pct(2.5)).toBe('250.0%')
    expect(pct(100)).toBe('10000.0%')
  })

  it('formats 0 and sub-kilobyte sizes as at least 1 KB', () => {
    expect(fileSize(0)).toBe('1 KB')
    expect(fileSize(500)).toBe('1 KB')
    expect(fileSize(1023)).toBe('1 KB')
  })

  it('formats kilobyte sizes rounded to the nearest KB', () => {
    expect(fileSize(1024)).toBe('1 KB')
    expect(fileSize(1536)).toBe('2 KB')
    expect(fileSize(42 * 1024)).toBe('42 KB')
    expect(fileSize(1024 * 1024 - 1)).toBe('1024 KB')
  })

  it('formats megabyte and gigabyte sizes in MB', () => {
    expect(fileSize(1024 * 1024)).toBe('1.0 MB')
    expect(fileSize(2.5 * 1024 * 1024)).toBe('2.5 MB')
    expect(fileSize(1024 * 1024 * 1024)).toBe('1024.0 MB')
    expect(fileSize(2.5 * 1024 * 1024 * 1024)).toBe('2560.0 MB')
  })
})
