/** Lines and styles from the API, loaded once per session, with names for display. */
import { useEffect, useState } from 'react'
import { listLines, listStyles, type Line, type StyleRow } from '../modules/production'

// Used only if the API can't be reached (sample-data mode), so the forms still work.
const FALLBACK_LINES: Line[] = [
  { id: 'L1', name: 'Line 1' },
  { id: 'L2', name: 'Line 2' },
]
const FALLBACK_STYLES: StyleRow[] = [{ id: 'ST-1042', name: "Men's pique polo" }]

let linesPromise: Promise<Line[]> | null = null
let stylesPromise: Promise<StyleRow[]> | null = null

export function useLines(): Line[] {
  const [lines, setLines] = useState<Line[]>(FALLBACK_LINES)
  useEffect(() => {
    linesPromise ??= listLines()
      .then((l) => (l.length ? l : FALLBACK_LINES))
      .catch(() => FALLBACK_LINES)
    let live = true
    void linesPromise.then((l) => live && setLines(l))
    return () => {
      live = false
    }
  }, [])
  return lines
}

export function useStyles(): StyleRow[] {
  const [styles, setStyles] = useState<StyleRow[]>(FALLBACK_STYLES)
  useEffect(() => {
    stylesPromise ??= listStyles()
      .then((s) => (s.length ? s : FALLBACK_STYLES))
      .catch(() => FALLBACK_STYLES)
    let live = true
    void stylesPromise.then((s) => live && setStyles(s))
    return () => {
      live = false
    }
  }, [])
  return styles
}

/** "L1" -> "Line 1" once the lines have loaded. */
export function useLineName(): (id: string) => string {
  const lines = useLines()
  return (id) => lines.find((l) => l.id === id)?.name ?? id
}
