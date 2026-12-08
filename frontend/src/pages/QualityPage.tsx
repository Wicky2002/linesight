import { PageHeader, Placeholder } from '../components/ui'

export function QualityPage() {
  return (
    <>
      <PageHeader title="Quality check" subtitle="Compare a piece with the golden sample to find defects and their cause." />
      <Placeholder issue={21} what="The inline quality check screen" />
    </>
  )
}
