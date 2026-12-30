/**
 * What the inspector shows the sewing operator about a defect, in Sinhala, Tamil or English.
 *
 * Fixed sentences, not AI: there are only six defect types, so a native speaker can check every note
 * once, and it always says what was found. It names the step and the first thing to look at, never the
 * person, their speed or their pay.
 */
import type { DefectType, Inspection } from './quality'

export type NoteLanguage = 'si' | 'ta' | 'en'

export const NOTE_LANGUAGES: { value: NoteLanguage; label: string }[] = [
  { value: 'si', label: 'සිංහල' },
  { value: 'ta', label: 'தமிழ்' },
  { value: 'en', label: 'English' },
]

type Phrases = {
  found: (what: string, step: string | null) => string
  and: string
  /** [what was found, what to look at first] */
  defects: Record<DefectType, [found: string, check: string]>
}

const PHRASES: Record<NoteLanguage, Phrases> = {
  en: {
    found: (what, step) => (step ? `At the “${step}” step we found ${what}.` : `We found ${what}.`),
    and: ' and ',
    defects: {
      skipped_stitches: ['skipped or uneven stitches', 'Please check the needle and the threading. If it happens again, call the mechanic.'],
      wrinkled_seam: ['a wrinkled seam', 'Please feed the fabric without pulling it. If it happens again, ask for the thread tension to be checked.'],
      crooked_pocket: ['a crooked pocket, placket or label', 'Please line the part up with the marks before sewing.'],
      loose_threads: ['loose thread ends', 'Please trim the thread ends after sewing.'],
      stain: ['a stain', 'Please check that hands, table and machine are clean. Also look for oil under the needle plate.'],
      other: ['a defect', 'Please show the piece to the supervisor.'],
    },
  },
  si: {
    found: (what, step) => (step ? `“${step}” පියවරේදී ${what} හමු වුණා.` : `${what} හමු වුණා.`),
    and: ' සහ ',
    defects: {
      skipped_stitches: ['මඟ හැරුණු හෝ අසමාන මැහුම්', 'කරුණාකර ඉඳිකටුව සහ නූල දමා ඇති ආකාරය බලන්න. නැවත සිදු වුණොත් මිකැනික්ට කියන්න.'],
      wrinkled_seam: ['රැලි වැටුණු මැස්මක්', 'කරුණාකර රෙද්ද නොඇද මහන්න. නැවත සිදු වුණොත් නූලේ ආතතිය පරීක්ෂා කරන්නට කියන්න.'],
      crooked_pocket: ['ඇද වූ සාක්කුවක්, බොත්තම් පටියක් හෝ ලේබලයක්', 'කරුණාකර මැසීමට පෙර කොටස සලකුණුවලට ගළපා තබන්න.'],
      loose_threads: ['ලිහිල් නූල් කෙළවරවල්', 'කරුණාකර මැසූ පසු නූල් කෙළවරවල් කපන්න.'],
      stain: ['පැල්ලමක්', 'කරුණාකර අත්, මේසය සහ මැෂිම පිරිසිදුදැයි බලන්න. ඉඳිකටු තහඩුව යට තෙල් තිබේදැයිත් බලන්න.'],
      other: ['දෝෂයක්', 'කරුණාකර මෙම කෑල්ල අධීක්ෂකට පෙන්වන්න.'],
    },
  },
  ta: {
    found: (what, step) => (step ? `“${step}” படியில் ${what} காணப்பட்டது.` : `${what} காணப்பட்டது.`),
    and: ' மற்றும் ',
    defects: {
      skipped_stitches: ['விடுபட்ட அல்லது சீரற்ற தையல்', 'தயவுசெய்து ஊசியையும் நூல் கோர்த்திருப்பதையும் பார்க்கவும். மீண்டும் நடந்தால் மெக்கானிக்கிடம் சொல்லவும்.'],
      wrinkled_seam: ['சுருங்கிய தையல்', 'தயவுசெய்து துணியை இழுக்காமல் தைக்கவும். மீண்டும் நடந்தால் நூலின் இறுக்கத்தைச் சரிபார்க்கச் சொல்லவும்.'],
      crooked_pocket: ['கோணலான பை, பட்டன் பட்டை அல்லது லேபிள்', 'தயவுசெய்து தைக்கும் முன் பகுதியைக் குறிகளுடன் சரியாகப் பொருத்தவும்.'],
      loose_threads: ['தளர்ந்த நூல் முனை', 'தயவுசெய்து தைத்த பின் நூல் முனைகளை வெட்டவும்.'],
      stain: ['கறை', 'தயவுசெய்து கைகள், மேசை, இயந்திரம் சுத்தமாக உள்ளனவா என்று பார்க்கவும். ஊசித் தட்டின் கீழ் எண்ணெய் உள்ளதா என்றும் பார்க்கவும்.'],
      other: ['குறைபாடு', 'தயவுசெய்து இந்த உருப்படியை மேற்பார்வையாளரிடம் காட்டவும்.'],
    },
  },
}

/** The defects to talk about: the inspector's correction if there is one, else the AI's serious ones. At most two. */
export function defectsToTell({ review, defects }: Pick<Inspection, 'review' | 'defects'>): DefectType[] {
  const serious = defects.filter((d) => d.severity !== 'minor')
  const ai = (serious.length ? serious : defects).map((d) => d.type)
  const types = !review ? ai : review.true_result === 'pass' ? [] : review.true_defects.length ? (review.true_defects as DefectType[]) : ai
  return [...new Set(types.map((t) => (t in PHRASES.en.defects ? t : 'other')))].slice(0, 2)
}

/** Two or three short sentences, or null when there is nothing to tell. */
export function operatorNote(inspection: Pick<Inspection, 'review' | 'defects'>, step: string | null, language: NoteLanguage): string | null {
  const p = PHRASES[language]
  const found = defectsToTell(inspection).map((t) => p.defects[t])
  if (!found.length) return null
  return [p.found(found.map(([what]) => what).join(p.and), step), ...found.map(([, check]) => check)].join(' ')
}
