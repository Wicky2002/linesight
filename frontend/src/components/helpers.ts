import { useEffect, useMemo, useRef } from 'react'

/** Object URL for previewing a picked file; revokes the previous one when the file changes. */
export function useObjectUrl(file: File | null): string | null {
  const url = useMemo(() => (file ? URL.createObjectURL(file) : null), [file])
  const prev = useRef<string | null>(null)
  useEffect(() => {
    if (prev.current && prev.current !== url) URL.revokeObjectURL(prev.current)
    prev.current = url
  }, [url])
  return url
}

export function pct(n: number, digits = 1): string {
  return `${(n * 100).toFixed(digits)}%`
}
