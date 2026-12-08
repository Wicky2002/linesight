import { PageHeader, Placeholder } from '../components/ui'

export function ApprovalsPage() {
  return (
    <>
      <PageHeader title="Approvals" subtitle="Big actions wait here for a yes or no." />
      <Placeholder issue={22} what="The approvals inbox" />
    </>
  )
}
