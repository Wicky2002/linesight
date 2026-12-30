/** Voice review of a time study (#24): "ignore cycle 3", "rating 95". See LiveVoice for the Live session. */
import { useTr } from '../i18n'
import { useEffect, useRef } from 'react'
import type { TimeStudy } from '../modules/timeStudy'
import { applyVoiceCall, systemInstruction, VOICE_TOOLS, type StudyChanges } from '../modules/voiceReview'
import { LiveVoice } from './LiveVoice'

type Props = { study: TimeStudy; apply: (changes: StudyChanges) => Promise<TimeStudy | null> }

export function VoiceReview({ study, apply }: Props) {
  const tr = useTr()
  const studyRef = useRef(study)
  useEffect(() => {
    studyRef.current = study
  }, [study])
  return (
    <LiveVoice
      tokenPath="/time-study/live-token"
      instruction={() => systemInstruction(studyRef.current)}
      tools={VOICE_TOOLS}
      label={tr('Review by voice')}
      greeting={tr('Listening. Try "ignore cycle 3" or "set the rating to 95".')}
      onCall={async (name, args) => {
        const outcome = applyVoiceCall(studyRef.current, name, args)
        if (!outcome.changes) return { ok: false, text: outcome.reply }
        const updated = await apply(outcome.changes)
        if (!updated) return { ok: false, text: 'Saving the change failed.' }
        studyRef.current = updated
        return { ok: true, text: `${outcome.reply} New SMV ${updated.smv.toFixed(2)} min.` }
      }}
    />
  )
}
