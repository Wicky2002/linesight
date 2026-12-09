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

/** Size in KB / MB for a file chip. */
export function fileSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}
