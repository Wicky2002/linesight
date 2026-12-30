/**
 * The app in English, Sinhala and Tamil.
 *
 *   const tr = useTr()              // in a component: re-renders when the language changes
 *   tr('Save')                      // the English text is the key
 *   tr('{n} photos', { n: 3 })      // values go in by name, so a translation can reorder them
 *
 * Text with no translation stays in English, so a missing entry never breaks a page. What Gemini or
 * the server writes (notes, reasons, explanations) is not translated here.
 */
import { useSyncExternalStore } from 'react'
import { si } from './si'
import { ta } from './ta'

export type Lang = 'en' | 'si' | 'ta'
type Vars = Record<string, string | number | null | undefined>

export const LANGS: { value: Lang; label: string }[] = [
  { value: 'en', label: 'English' },
  { value: 'si', label: 'සිංහල' },
  { value: 'ta', label: 'தமிழ்' },
]
const WORDS: Record<Exclude<Lang, 'en'>, Record<string, string>> = { si, ta }
/** Browsers without Sinhala or Tamil dates use the second one, so the day still comes before the month. */
const LOCALES: Record<Exclude<Lang, 'en'>, string[]> = { si: ['si-LK', 'en-GB'], ta: ['ta-LK', 'en-GB'] }
const KEY = 'linesight.lang'

function saved(): Lang {
  try {
    const v = localStorage.getItem(KEY)
    return v === 'si' || v === 'ta' ? v : 'en'
  } catch {
    return 'en' // storage blocked, or no browser (tests)
  }
}

let current: Lang = saved()
const listeners = new Set<() => void>()
if (typeof document !== 'undefined') document.documentElement.lang = current

export const getLang = (): Lang => current

export function setLang(lang: Lang): void {
  current = lang
  try {
    localStorage.setItem(KEY, lang)
  } catch {
    // Not saved: the choice lasts until the page is reloaded.
  }
  if (typeof document !== 'undefined') document.documentElement.lang = lang
  listeners.forEach((f) => f())
}

/** For dates and times. Undefined in English: the browser's own format, as before. */
export const dateLocale = (): string[] | undefined => (current === 'en' ? undefined : LOCALES[current])

export function tr(text: string, vars?: Vars): string {
  const found = current === 'en' ? text : (WORDS[current][text] ?? text)
  return vars ? found.replace(/\{(\w+)\}/g, (all, name: string) => (name in vars ? String(vars[name] ?? '') : all)) : found
}

function subscribe(f: () => void): () => void {
  listeners.add(f)
  return () => listeners.delete(f)
}

/** The language in use; the component re-renders when it changes. */
export function useLang(): Lang {
  return useSyncExternalStore(subscribe, getLang, () => 'en')
}

export function useTr(): typeof tr {
  useLang()
  return tr
}
