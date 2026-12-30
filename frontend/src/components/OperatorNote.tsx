/** "Tell the operator": what was found and what to look at first, in the operator's language. Shown, never sent. */
import { useTr } from '../i18n'
import { useState } from 'react'
import { NOTE_LANGUAGES, operatorNote, type NoteLanguage } from '../modules/operatorNote'
import type { Inspection } from '../modules/quality'

export function OperatorNote({ inspection, step }: { inspection: Inspection; step: string | null }) {
  const tr = useTr()
  const [language, setLanguage] = useState<NoteLanguage | null>(null)
  if (!operatorNote(inspection, step, 'en')) return null
  return (
    <div className="operator-note">
      <div className="row">
        <span className="small">{tr('Tell the operator in')}</span>
        {NOTE_LANGUAGES.map((l) => (
          <button key={l.value} type="button" lang={l.value} className="btn btn-small" aria-pressed={language === l.value} onClick={() => setLanguage(l.value)}>
            {l.label}
          </button>
        ))}
      </div>
      {language && (
        <div role="status">
          <p className="operator-note-text" lang={language}>
            {operatorNote(inspection, step, language)}
          </p>
          {language !== 'en' && <p className="muted small">{tr('In English: {english}', { english: operatorNote(inspection, step, 'en') })}</p>}
        </div>
      )}
    </div>
  )
}
