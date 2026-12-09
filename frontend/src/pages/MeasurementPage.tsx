import { PageHeader, Placeholder } from '../components/ui'

export function MeasurementPage() {
  return (
    <>
      <PageHeader title="Final measurement" subtitle="Measure garments on the marker mat and check them against the size chart." />
      <Placeholder issue={21} what="The final measurement screen" />
    </>
  )
}
