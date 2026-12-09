import type { Role } from './auth/roles'

export type NavItem = {
  path: string
  label: string
  /** who sees it in the menu and may open the page */
  roles: readonly Role[]
  group: 'Overview' | 'Engineering' | 'Quality' | 'Automation' | 'System'
}

export const NAV: readonly NavItem[] = [
  { path: '/dashboard', label: 'Dashboard', roles: ['manager', 'admin', 'supervisor', 'merchandiser', 'maintenance'], group: 'Overview' },
  { path: '/production', label: 'Production', roles: ['manager', 'admin', 'supervisor', 'merchandiser', 'engineer'], group: 'Overview' },
  { path: '/time-study', label: 'Time study', roles: ['engineer', 'manager', 'admin'], group: 'Engineering' },
  { path: '/line-planning', label: 'Line planning', roles: ['engineer', 'manager', 'admin'], group: 'Engineering' },
  { path: '/quality', label: 'Quality check', roles: ['inspector', 'manager', 'admin'], group: 'Quality' },
  { path: '/measurement', label: 'Final measurement', roles: ['inspector', 'manager', 'merchandiser', 'admin'], group: 'Quality' },
  { path: '/workflows', label: 'Workflows', roles: ['manager', 'admin', 'supervisor'], group: 'Automation' },
  { path: '/approvals', label: 'Approvals', roles: ['manager', 'admin'], group: 'Automation' },
  { path: '/system', label: 'System status', roles: ['admin'], group: 'System' },
]

export function visibleNav(role: Role | null): NavItem[] {
  return role ? NAV.filter((item) => item.roles.includes(role)) : []
}

export function canOpen(role: Role | null, path: string): boolean {
  const item = NAV.find((i) => i.path === path)
  return Boolean(role && item && item.roles.includes(role))
}

/** Landing page after login. */
export function homeFor(role: Role | null): string {
  return visibleNav(role)[0]?.path ?? '/no-role'
}
