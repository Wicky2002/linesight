/** Light / dark / follow the computer. Dark is its own palette (index.css), not an automatic flip. */
import { useTr } from '../i18n'
import { useEffect, useState } from 'react'
import { MonitorIcon, MoonIcon, SunIcon } from '../components/icons'

type Theme = 'system' | 'light' | 'dark'
const KEY = 'linesight.theme'
const OPTIONS: { value: Theme; label: string; Icon: typeof SunIcon }[] = [
  { value: 'system', label: 'Match this device', Icon: MonitorIcon },
  { value: 'light', label: 'Light', Icon: SunIcon },
  { value: 'dark', label: 'Dark', Icon: MoonIcon },
]

export function ThemeSwitch() {
  const tr = useTr()
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem(KEY) as Theme | null) ?? 'system')
  useEffect(() => {
    const root = document.documentElement
    if (theme === 'system') root.removeAttribute('data-theme')
    else root.setAttribute('data-theme', theme)
    localStorage.setItem(KEY, theme)
  }, [theme])
  return (
    <div className="segmented segmented-icons" role="group" aria-label={tr('Colour theme')}>
      {OPTIONS.map(({ value, label, Icon }) => (
        <button key={value} type="button" aria-pressed={theme === value} aria-label={tr(label)} title={tr(label)} onClick={() => setTheme(value)}>
          <Icon size={15} />
        </button>
      ))}
    </div>
  )
}
