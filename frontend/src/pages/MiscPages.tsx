import { useTr } from '../i18n'
import { Link } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { homeFor } from '../nav'
import { Card, PageHeader } from '../components/ui'

export function NoRolePage() {
  const tr = useTr()
  return (
    <>
      <PageHeader title={tr('No role yet')} />
      <Card>
        <p>{tr("Your account doesn't have a role yet. Ask an admin to give you one (engineer, inspector, manager or admin), then sign in again.")}</p>
      </Card>
    </>
  )
}

export function NotFoundPage() {
  const tr = useTr()
  const { user } = useAuth()
  return (
    <>
      <PageHeader title={tr('Page not found')} />
      <Card>
        <Link to={homeFor(user?.role ?? null)}>{tr('Go to your home page')}</Link>
      </Card>
    </>
  )
}
