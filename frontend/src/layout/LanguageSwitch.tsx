/** English / සිංහල / தமிழ். Each name is in its own script, so a person finds theirs whatever is on now. */
import { LANGS, setLang, useLang } from '../i18n'

export function LanguageSwitch() {
  const lang = useLang()
  return (
    <div className="segmented" role="group" aria-label="Language / භාෂාව / மொழி">
      {LANGS.map((l) => (
        <button key={l.value} type="button" lang={l.value} aria-pressed={lang === l.value} onClick={() => setLang(l.value)}>
          {l.label}
        </button>
      ))}
    </div>
  )
}
