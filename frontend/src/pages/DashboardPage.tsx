import { PageHeader, Placeholder } from '../components/ui'

export function DashboardPage() {
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Line speed, bottleneck, defects, pass rate and items to approve." />
      <Placeholder issue={23} what="The manager dashboard" />
    </>
  )
}
