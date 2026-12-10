import { describe, expect, it } from 'vitest'
import { DEMO_USERS, ROLES, demoLoginTitle } from './roles'

describe('demo login', () => {
  it('says "no Firebase config" only when there is none', () => {
    expect(demoLoginTitle(false)).toBe('Demo login (no Firebase config)')
    expect(demoLoginTitle(true)).toBe('Demo login (local demo mode)')
  })

  it('names the seeded person for every role (matches backend/app/seed_data.py)', () => {
    for (const r of ROLES) expect(DEMO_USERS[r].name.length).toBeGreaterThan(0)
    expect(DEMO_USERS.engineer).toEqual({ id: 'u-eng', name: 'Tharindu Rajapaksha' })
    expect(DEMO_USERS.inspector).toEqual({ id: 'u-qi', name: 'Ruwan Jayasinghe' })
    expect(DEMO_USERS.manager).toEqual({ id: 'u-manager', name: 'Nadeesha Perera' })
  })
})
