/**
 * What a workflow does, as short lines the manager reads before turning it on.
 *
 * English is the server's own summary (backend/app/workflows/builder.py, summarize). Sinhala and Tamil
 * are built here from the same workflow, not by AI, so they always say what will really run. If the
 * workflow has something these words don't cover, the English lines are shown instead.
 */
import type { Lang } from '../i18n'
import { summaryLines, type Action, type Condition, type Workflow } from './workflows'

type Step = { label: string; text: string }
type Words = {
  labels: [when: string, check: string, then: string, approval: string]
  days: Record<string, string>
  everyDay: string
  schedule: (days: string, time: string) => string
  events: Record<string, string>
  metrics: Record<string, string>
  status: Record<string, string>
  on: (line: string) => string
  lastHours: (n: number) => string
  averagedOver: (n: number) => string
  ops: Record<string, (v: string) => string>
  repeat: (scope: string, n: number) => string
  join: { all: string; any: string }
  condition: (all: string) => string
  always: string
  toolsDecide: string
  /** "to the line supervisor" */
  to: Record<string, string>
  actions: Record<string, (to: string, a: Action) => string>
  next: string
  approval: string
  noApproval: string
}

const SI: Words = {
  labels: ['කවදාද', 'කොන්දේසිය', 'එවිට', 'අනුමැතිය'],
  days: { mon: 'සඳුදා', tue: 'අඟහරුවාදා', wed: 'බදාදා', thu: 'බ්‍රහස්පතින්දා', fri: 'සිකුරාදා', sat: 'සෙනසුරාදා', sun: 'ඉරිදා' },
  everyDay: 'සෑම දිනකම',
  schedule: (days, time) => `${days} ${time} ට, පෙර දිනයේ දත්ත බලා.`,
  events: {
    'inspection.completed': 'ලයින් පරීක්ෂාවක් සුරැකෙන සෑම විටම.',
    'batch.measured': 'බැච් එකක අවසන් මිනුම් ඉවර වන සෑම විටම.',
    'output.logged': 'අධීක්ෂක ලයින් එකක පැයක නිපැයුම සටහන් කරන සෑම විටම.',
    'style.started': 'ලයින් එකක් අලුත් ස්ටයිල් එකක් පටන් ගන්නා සෑම විටම.',
  },
  metrics: { defect_rate: 'දෝෂ අනුපාතය', batch_pass_rate: 'බැච් එකේ සමත් අනුපාතය', batch_status: 'බැච් එකේ ප්‍රතිඵලය', output_vs_target: 'ඉලක්කයට සාපේක්ෂව නිපැයුම' },
  status: { pass: 'සමත්', fail: 'අසමත්', check_by_hand: 'අතින් පරීක්ෂා කළ යුතුයි' },
  on: (line) => `${line} හි `,
  lastHours: (n) => ` (පසුගිය පැය ${n} තුළ)`,
  averagedOver: (n) => ` (පැය ${n} ක සාමාන්‍යය)`,
  ops: {
    '>': (v) => `${v} ට වඩා වැඩි නම්`,
    '>=': (v) => `${v} හෝ ඊට වැඩි නම්`,
    '<': (v) => `${v} ට වඩා අඩු නම්`,
    '<=': (v) => `${v} හෝ ඊට අඩු නම්`,
    '==': (v) => `${v} නම්`,
    '!=': (v) => `${v} නොවේ නම්`,
  },
  repeat: (scope, n) => `${scope}එකම පියවරෙන් එකම දෝෂය එක දිගට ${n} වතාවක් ආවොත්`,
  join: { all: ' සහ ', any: ' හෝ ' },
  condition: (all) => `${all}.`,
  always: 'සැමවිටම (කොන්දේසි නැත).',
  toolsDecide: 'සැමවිටම; කිව යුතු දේ පහත පියවර තීරණය කරයි.',
  to: {
    manager: 'ඔබට (කළමනාකරු)',
    supervisor: 'ලයින් අධීක්ෂකට',
    inspector: 'තත්ත්ව පරීක්ෂකට',
    engineer: 'කාර්මික ඉංජිනේරුට',
    merchandiser: 'මර්චන්ඩයිසර්ට',
    maintenance: 'නඩත්තු අංශයට',
  },
  actions: {
    send_report: (to) => `${to} දිනපතා වාර්තාව යවන්න`,
    send_alert: (to, a) => `${to} දැනුම් දෙන්න${a.channel ? ` (${a.channel})` : ''}`,
    send_email: (to) => `${to} ඊමේල් එකක් යවන්න`,
    hold_batch: () => 'බැච් එක රඳවා තබන්න',
    create_ticket: () => 'නඩත්තු ටිකට් එකක් දමන්න',
    find_cause: (to) => `පියවරේ දෝෂ එන්නේ ඇයිදැයි සොයා (කාල අධ්‍යයනය, ලයින් සැලසුම, ටිකට්) ${to} කියන්න`,
    rebalance_line: () => 'මනින ලද SMV වලින් අලුත් ලයින් සැලසුමක් සකසා කළමනාකරුගේ අනුමැතියට යවන්න',
    check_shipments: (to) => `විවෘත ඕඩර් සියල්ල බලා, ප්‍රමාද වන හෝ කාලය මදි ඒවා ගැන ${to} දැනුම් දෙන්න`,
    schedule_time_studies: (to, a) => `මෑතකදී මැන නැති සෑම පියවරකටම වැඩ කරන දින ${a.days ?? '?'} ක් ඇතුළත කාල අධ්‍යයනයක් යොදා ${to} කියන්න`,
  },
  next: '; ඉන්පසු ',
  approval: 'ක්‍රියාත්මක වීමට පෙර කෙනෙක් අනුමත කළ යුතුයි.',
  noApproval: 'අවශ්‍ය නැත (පණිවිඩ සහ බැලීම් පමණයි).',
}

const TA: Words = {
  labels: ['எப்போது', 'நிபந்தனை', 'பிறகு', 'ஒப்புதல்'],
  days: { mon: 'திங்கள்', tue: 'செவ்வாய்', wed: 'புதன்', thu: 'வியாழன்', fri: 'வெள்ளி', sat: 'சனி', sun: 'ஞாயிறு' },
  everyDay: 'தினமும்',
  schedule: (days, time) => `${days} ${time} மணிக்கு, முந்தைய நாளின் தரவைப் பார்த்து.`,
  events: {
    'inspection.completed': 'லைனில் ஒரு ஆய்வு சேமிக்கப்படும் ஒவ்வொரு முறையும்.',
    'batch.measured': 'ஒரு தொகுதியின் இறுதி அளவீடு முடியும் ஒவ்வொரு முறையும்.',
    'output.logged': 'மேற்பார்வையாளர் ஒரு லைனின் மணிநேர உற்பத்தியைப் பதிவு செய்யும் ஒவ்வொரு முறையும்.',
    'style.started': 'ஒரு லைன் புதிய ஸ்டைலைத் தொடங்கும் ஒவ்வொரு முறையும்.',
  },
  metrics: { defect_rate: 'குறைபாட்டு விகிதம்', batch_pass_rate: 'தொகுதியின் தேர்ச்சி விகிதம்', batch_status: 'தொகுதியின் முடிவு', output_vs_target: 'இலக்குடன் ஒப்பிட்ட உற்பத்தி' },
  status: { pass: 'தேர்ச்சி', fail: 'தோல்வி', check_by_hand: 'கையால் சரிபார்க்கவும்' },
  on: (line) => `${line} இல் `,
  lastHours: (n) => ` (கடந்த ${n} மணி நேரத்தில்)`,
  averagedOver: (n) => ` (${n} மணி நேர சராசரி)`,
  ops: {
    '>': (v) => `${v}-ஐ விட அதிகமாக இருந்தால்`,
    '>=': (v) => `${v} அல்லது அதற்கு மேல் இருந்தால்`,
    '<': (v) => `${v}-ஐ விடக் குறைவாக இருந்தால்`,
    '<=': (v) => `${v} அல்லது அதற்குக் கீழ் இருந்தால்`,
    '==': (v) => `${v} என்றால்`,
    '!=': (v) => `${v} இல்லை என்றால்`,
  },
  repeat: (scope, n) => `${scope}ஒரே படியிலிருந்து ஒரே குறைபாடு தொடர்ந்து ${n} முறை வந்தால்`,
  join: { all: ' மற்றும் ', any: ' அல்லது ' },
  condition: (all) => `${all}.`,
  always: 'எப்போதும் (நிபந்தனை இல்லை).',
  toolsDecide: 'எப்போதும்; எதைச் சொல்ல வேண்டும் என்பதைக் கீழுள்ள படிகள் முடிவு செய்யும்.',
  to: {
    manager: 'உங்களுக்கு (மேலாளர்)',
    supervisor: 'லைன் மேற்பார்வையாளருக்கு',
    inspector: 'தர ஆய்வாளருக்கு',
    engineer: 'தொழில்துறை பொறியாளருக்கு',
    merchandiser: 'மெர்ச்சண்டைசருக்கு',
    maintenance: 'பராமரிப்புப் பிரிவுக்கு',
  },
  actions: {
    send_report: (to) => `${to} தினசரி அறிக்கையை அனுப்பவும்`,
    send_alert: (to, a) => `${to} எச்சரிக்கை அனுப்பவும்${a.channel ? ` (${a.channel})` : ''}`,
    send_email: (to) => `${to} மின்னஞ்சல் அனுப்பவும்`,
    hold_batch: () => 'தொகுதியை நிறுத்தி வைக்கவும்',
    create_ticket: () => 'பராமரிப்பு டிக்கெட் ஒன்றைத் திறக்கவும்',
    find_cause: (to) => `அந்தப் படியில் ஏன் குறைபாடுகள் வருகின்றன என்று கண்டறிந்து (நேர ஆய்வு, லைன் திட்டம், டிக்கெட்டுகள்) ${to} சொல்லவும்`,
    rebalance_line: () => 'அளந்த SMV-களுடன் புதிய லைன் திட்டத்தை வரைந்து மேலாளரின் ஒப்புதலுக்கு அனுப்பவும்',
    check_shipments: (to) => `திறந்த ஆர்டர்கள் அனைத்தையும் கணித்து, தாமதமாகும் அல்லது நேரம் போதாதவை பற்றி ${to} எச்சரிக்கவும்`,
    schedule_time_studies: (to, a) => `சமீபத்தில் அளக்கப்படாத ஒவ்வொரு படிக்கும் ${a.days ?? '?'} வேலை நாட்களுக்குள் நேர ஆய்வைத் திட்டமிட்டு ${to} சொல்லவும்`,
  },
  next: '; பிறகு ',
  approval: 'செயல்படும் முன் ஒருவர் ஒப்புதல் அளிக்க வேண்டும்.',
  noApproval: 'தேவையில்லை (செய்திகளும் சரிபார்ப்புகளும் மட்டும்).',
}

/** These decide for themselves what is worth saying (SELF_FILTERING in backend/app/workflows/schema.py). */
const TOOLS_DECIDE = ['find_cause', 'check_shipments', 'schedule_time_studies']

function condition(c: Condition, w: Words): string | null {
  const scope = c.line_id ? w.on(c.line_id) : ''
  if (c.metric === 'repeat_defect') return c.value == null ? null : w.repeat(scope, c.value)
  const value = c.metric === 'batch_status' ? w.status[c.status ?? ''] : c.value == null ? undefined : `${c.value}%`
  const [metric, op] = [w.metrics[c.metric], w.ops[c.op]]
  if (!metric || !op || !value) return null
  const over = c.metric === 'output_vs_target' ? w.averagedOver(c.hours || 1) : c.metric === 'defect_rate' && c.hours ? w.lastHours(c.hours) : ''
  return `${scope}${metric}${over} ${op(value)}`
}

function translated({ workflow: wf }: Workflow, w: Words): Step[] | null {
  const t = wf.trigger
  const days = t.days ?? []
  const when = t.type === 'schedule' ? t.time && w.schedule(days.length === 7 ? w.everyDay : days.map((d) => w.days[d] ?? d).join(', '), t.time) : w.events[t.event ?? '']
  const conditions = wf.conditions.map((c) => condition(c, w))
  const actions = wf.actions.map((a) => {
    const to = a.to_role ? w.to[a.to_role] : ''
    return to === undefined ? null : (w.actions[a.tool]?.(to, a) ?? null)
  })
  if (!when || conditions.includes(null) || actions.includes(null)) return null
  const check = conditions.length ? w.condition(conditions.join(w.join[wf.match ?? 'all'])) : wf.actions.some((a) => TOOLS_DECIDE.includes(a.tool)) ? w.toolsDecide : w.always
  const texts = [when, check, `${actions.join(w.next)}.`, wf.needs_approval ? w.approval : w.noApproval]
  return texts.map((text, i) => ({ label: w.labels[i], text }))
}

export function workflowSteps(wf: Workflow, lang: Lang): Step[] {
  return (lang === 'en' ? null : translated(wf, lang === 'si' ? SI : TA)) ?? summaryLines(wf.summary)
}
