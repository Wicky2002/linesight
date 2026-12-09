import { describe, expect, it } from 'vitest'
import { colorFor, dayLabel, delta, formatNum, niceTicks } from './chartMath'

describe('chart maths', () => {
  it('ticks are round steps from 0 that cover the max', () => {
    expect(niceTicks(60)).toEqual([0, 20, 40, 60])
    expect(niceTicks(57)).toEqual([0, 20, 40, 60])
    expect(niceTicks(8.3)).toEqual([0, 2.5, 5, 7.5, 10])
    expect(niceTicks(0)).toEqual([0, 1])
    expect(niceTicks(2, 4, true)).toEqual([0, 1, 2])
  })

  it('numbers are compact past 10,000', () => {
    expect(formatNum(1284)).toBe('1,284')
    expect(formatNum(12_900)).toBe('12.9K')
    expect(formatNum(3.14)).toBe('3.1')
    expect(formatNum(54.0)).toBe('54')
  })

  it('change is relative to the earlier period, null without a base', () => {
    expect(delta(110, 100)).toBeCloseTo(10)
    expect(delta(90, 100)).toBeCloseTo(-10)
    expect(delta(5, 0)).toBeNull()
    expect(delta(null, 3)).toBeNull()
  })

  it('a line keeps its colour when others are filtered out', () => {
    const all = ['L1', 'L2']
    expect(colorFor('L2', all)).toBe('var(--series-2)')
    expect(colorFor('L2', all)).toBe(colorFor('L2', ['L1', 'L2']))
  })

  it('day labels', () => {
    expect(dayLabel('2026-12-09')).toBe('9 Dec')
    expect(dayLabel('2026-12-09', true)).toBe('Wed 9 Dec')
  })
})
