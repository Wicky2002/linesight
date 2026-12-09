/** Light / dark / follow the computer. Dark is its own palette (index.css), not an automatic flip. */
import { useEffect, useState } from 'react'

type Theme = 'system' | 'light' | 'dark'
const KEY = 'linesight.theme'

export function ThemeSwitch() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem(KEY) as Theme | null) ?? 'system')
  useEffect(() => {
    const root = document.documentElement
    if (theme === 'system') root.removeAttribute('data-theme')
    else root.setAttribute('data-theme', theme)
    localStorage.setItem(KEY, theme)
  }, [theme])
  return (
    <select className="theme-switch" value={theme} onChange={(e) => setTheme(e.target.value as Theme)} aria-label="Colour theme">
      <option value="system">Theme: system</option>
      <option value="light">Theme: light</option>
      <option value="dark">Theme: dark</option>
    </select>
  )
}
