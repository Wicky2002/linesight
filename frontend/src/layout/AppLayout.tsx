import { useTr } from '../i18n'
import { NavLink, Navigate, Outlet } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { ROLE_LABELS } from '../auth/roles'
import { visibleNav, type NavItem } from '../nav'
import { LanguageSwitch } from './LanguageSwitch'
import { ThemeSwitch } from './ThemeSwitch'
import { Logo } from '../components/icons'

export function AppLayout() {
  const tr = useTr()
  const { user, demoMode, signOut } = useAuth()
  if (!user) return <Navigate to="/login" replace />

  const groups = new Map<NavItem['group'], NavItem[]>()
  for (const item of visibleNav(user.role)) groups.set(item.group, [...(groups.get(item.group) ?? []), item])

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <Logo />
          LineSight
        </div>
        <nav aria-label={tr('Main')}>
          {[...groups].map(([group, items]) => (
            <div key={group} className="nav-group">
              <div className="nav-group-label">{tr(group)}</div>
              {items.map((item) => (
                <NavLink key={item.path} to={item.path} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
                  {tr(item.label)}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      <div className="main">
        <header className="topbar">
          {demoMode && <span className="pill pill-check">{tr('Demo login')}</span>}
          <span className="spacer" />
          <LanguageSwitch />
          <ThemeSwitch />
          <span className="user">
            <strong>{user.displayName}</strong>
            <span className="muted"> · {user.role ? tr(ROLE_LABELS[user.role]) : tr('No role')}</span>
          </span>
          <button className="btn btn-ghost" onClick={() => void signOut()}>{tr('Sign out')}</button>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
