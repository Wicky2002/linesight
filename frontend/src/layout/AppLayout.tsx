import { NavLink, Navigate, Outlet } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { ROLE_LABELS } from '../auth/roles'
import { visibleNav, type NavItem } from '../nav'
import { ThemeSwitch } from './ThemeSwitch'

export function AppLayout() {
  const { user, demoMode, signOut } = useAuth()
  if (!user) return <Navigate to="/login" replace />

  const groups = new Map<NavItem['group'], NavItem[]>()
  for (const item of visibleNav(user.role)) groups.set(item.group, [...(groups.get(item.group) ?? []), item])

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden>
            ▦
          </span>
          LineSight
        </div>
        <nav aria-label="Main">
          {[...groups].map(([group, items]) => (
            <div key={group} className="nav-group">
              <div className="nav-group-label">{group}</div>
              {items.map((item) => (
                <NavLink key={item.path} to={item.path} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      <div className="main">
        <header className="topbar">
          {demoMode && <span className="pill pill-check">Demo login</span>}
          <span className="spacer" />
          <ThemeSwitch />
          <span className="user">
            <strong>{user.displayName}</strong>
            <span className="muted"> · {user.role ? ROLE_LABELS[user.role] : 'No role'}</span>
          </span>
          <button className="btn btn-ghost" onClick={() => void signOut()}>
            Sign out
          </button>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
