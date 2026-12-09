import { Link } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { homeFor } from '../nav'
import { Card, PageHeader } from '../components/ui'

export function NoRolePage() {
  return (
    <>
      <PageHeader title="No role yet" />
      <Card>
        <p>Your account doesn't have a role yet. Ask an admin to give you one (engineer, inspector, manager or admin), then sign in again.</p>
      </Card>
    </>
  )
}

export function NotFoundPage() {
  const { user } = useAuth()
  return (
    <>
      <PageHeader title="Page not found" />
      <Card>
        <Link to={homeFor(user?.role ?? null)}>Go to your home page</Link>
      </Card>
    </>
  )
}
