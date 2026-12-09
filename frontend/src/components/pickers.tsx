/** Line and style pickers that show real names from the API. */
import { useLines, useStyles } from './useCatalog'

export function LineSelect({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const lines = useLines()
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {lines.map((l) => (
        <option key={l.id} value={l.id}>
          {l.name}
        </option>
      ))}
    </select>
  )
}

export function StyleSelect({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const styles = useStyles()
  const known = styles.some((s) => s.id === value)
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} required>
      {!known && value && <option value={value}>{value}</option>}
      {styles.map((s) => (
        <option key={s.id} value={s.id}>
          {s.id} · {s.name}
        </option>
      ))}
    </select>
  )
}
