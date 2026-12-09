import { describe, expect, it } from 'vitest'
import { canOpen, homeFor, visibleNav } from './nav'

describe('role-based navigation', () => {
  it('engineers see engineering pages only', () => {
    expect(visibleNav('engineer').map((i) => i.path)).toEqual(['/production', '/time-study', '/line-planning'])
  })

  it('inspectors see quality pages only', () => {
    expect(visibleNav('inspector').map((i) => i.path)).toEqual(['/quality', '/measurement'])
  })

  it('managers land on the dashboard and can open approvals', () => {
    expect(homeFor('manager')).toBe('/dashboard')
    expect(canOpen('manager', '/approvals')).toBe(true)
  })

  it('an inspector cannot open approvals or workflows', () => {
    expect(canOpen('inspector', '/approvals')).toBe(false)
    expect(canOpen('inspector', '/workflows')).toBe(false)
  })

  it('supervisors see the dashboard and workflows', () => {
    expect(visibleNav('supervisor').map((i) => i.path)).toEqual(['/dashboard', '/production', '/workflows'])
    expect(canOpen('merchandiser', '/dashboard')).toBe(true)
    expect(canOpen('merchandiser', '/quality')).toBe(false)
  })

  it('a user with no role sees nothing', () => {
    expect(visibleNav(null)).toEqual([])
    expect(homeFor(null)).toBe('/no-role')
  })
})
