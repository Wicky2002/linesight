import { PageHeader, Placeholder } from '../components/ui'

export function WorkflowsPage() {
  return (
    <>
      <PageHeader title="Workflows" subtitle="Describe an automatic task in plain words; review and test it before turning it on." />
      <Placeholder issue={22} what="The workflow builder" />
    </>
  )
}
