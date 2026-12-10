// Same list as backend/app/auth.py (AuthRole). admin passes every check.
export const ROLES = ['engineer', 'inspector', 'manager', 'admin', 'supervisor', 'merchandiser', 'maintenance'] as const
export type Role = (typeof ROLES)[number]

export const ROLE_LABELS: Record<Role, string> = {
  engineer: 'Industrial engineer',
  inspector: 'Quality inspector',
  manager: 'Manager',
  admin: 'Admin',
  supervisor: 'Line supervisor',
  merchandiser: 'Merchandiser',
  maintenance: 'Maintenance',
}

/**
 * Seed users (backend/app/seed_data.py) used by demo login. With the backend in
 * AUTH_MODE=dev, demo login sends `X-Dev-User: <id>` so the real API knows who you are.
 */
export const DEMO_USERS: Record<Role, { id: string; name: string }> = {
  engineer: { id: 'u-eng', name: 'Tharindu Rajapaksha' },
  inspector: { id: 'u-qi', name: 'Ruwan Jayasinghe' },
  manager: { id: 'u-manager', name: 'Nadeesha Perera' },
  admin: { id: 'u-admin', name: 'LineSight Admin' },
  supervisor: { id: 'u-sup-l1', name: 'Kasun Silva' },
  merchandiser: { id: 'u-merch', name: 'Ishara Bandara' },
  maintenance: { id: 'u-maint', name: 'Chamara Weerasinghe' },
}

/** Heading for the demo role picker: says why there is no password form. */
export function demoLoginTitle(firebaseConfigured: boolean): string {
  return firebaseConfigured ? 'Demo login (local demo mode)' : 'Demo login (no Firebase config)'
}

export function isRole(value: unknown): value is Role {
  return typeof value === 'string' && (ROLES as readonly string[]).includes(value)
}
