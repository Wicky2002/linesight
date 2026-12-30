import { useTr } from '../i18n'
import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { canOpen } from '../nav'
import { Card, PageHeader } from './ui'

/** Redirects to /login when signed out; shows "not allowed" when the role can't open the page. */
export function RequireRole({ path, children }: { path: string; children: ReactNode }) {
  const tr = useTr()
  const { user } = useAuth()
  const location = useLocation()
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (!canOpen(user.role, path)) {
    return (
      <>
        <PageHeader title={tr('Not allowed')} />
        <Card>
          <p>{tr("Your role can't open this page. Ask a manager or admin if you need access.")}</p>
        </Card>
      </>
    )
  }
  return <>{children}</>
}
