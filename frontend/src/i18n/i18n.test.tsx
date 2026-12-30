// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { ROLE_LABELS } from '../auth/roles'
import { LanguageSwitch } from '../layout/LanguageSwitch'
import { NAV } from '../nav'
import { POINT_LABELS } from '../modules/measurement'
import { RISK_TEXT } from '../modules/production'
import { DEFECT_LABELS, defectName } from '../modules/quality'
import { workflowSteps } from '../modules/workflowSteps'
import { EXAMPLE_REQUESTS, KIND_LABELS, TOOL_LABELS, type Workflow } from '../modules/workflows'
import { setLang, tr, useTr } from './index'
import { si } from './si'
import { ta } from './ta'

afterEach(() => {
  cleanup()
  act(() => setLang('en'))
})

const SOURCES = import.meta.glob<string>(['../**/*.ts', '../**/*.tsx', '!../**/*.test.*', '!../i18n/*'], { query: '?raw', import: 'default', eager: true })

/** Every tr('...') in the app, as the string the code would pass. */
function used(): string[] {
  const keys = new Set<string>()
  for (const source of Object.values(SOURCES))
    for (const m of source.matchAll(/\btr\(\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")/g)) keys.add((m[1] ?? m[2]).replace(/\\(.)/g, '$1'))
  return [...keys]
}

const LABELS = [
  ...Object.values(ROLE_LABELS),
  ...NAV.flatMap((n) => [n.label, n.group]),
  ...Object.values(POINT_LABELS),
  ...Object.values(RISK_TEXT),
  ...Object.values(DEFECT_LABELS),
  ...Object.values(KIND_LABELS),
  ...Object.values(TOOL_LABELS),
  ...EXAMPLE_REQUESTS,
]
const holes = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort()

describe.each([
  ['Sinhala', si, /[\u0D80-\u0DFF]/, /[\u0B80-\u0BFF]/],
  ['Tamil', ta, /[\u0B80-\u0BFF]/, /[\u0D80-\u0DFF]/],
])('%s', (_, words, script, other) => {
  it('covers every text in the app', () => {
    expect(used().length).toBeGreaterThan(400)
    expect([...used(), ...LABELS].filter((k) => !words[k])).toEqual([])
  })

  it('keeps every {value} and stays in its own script', () => {
    const wrong = Object.entries(words).filter(([en, text]) => String(holes(en)) !== String(holes(text)) || other.test(text))
    expect(wrong).toEqual([])
    expect(Object.values(words).filter((t) => script.test(t)).length).toBeGreaterThan(500)
  })
})

describe('tr', () => {
  it('fills in values, and falls back to English for unknown text', () => {
    expect(tr('{n} photos', { n: 3 })).toBe('3 photos')
    act(() => setLang('si'))
    expect(tr('{n} photos', { n: 3 })).toBe('ඡායාරූප 3')
    expect(tr('Not translated {x}', { x: 1 })).toBe('Not translated 1')
    expect(defectName('skipped_stitches')).toBe(si['Skipped stitches'])
    act(() => setLang('en'))
    expect(defectName('skipped_stitches')).toBe('skipped stitches')
  })
})

function Page() {
  const t = useTr()
  return (
    <>
      <LanguageSwitch />
      <h1>{t('Workflows')}</h1>
      <input aria-label="request" defaultValue="" />
    </>
  )
}

describe('LanguageSwitch', () => {
  it('changes the page at once, remembers the choice and keeps what was typed', () => {
    render(<Page />)
    fireEvent.change(screen.getByLabelText('request'), { target: { value: 'half a request' } })
    fireEvent.click(screen.getByText('தமிழ்'))
    expect(screen.getByRole('heading').textContent).toBe(ta.Workflows)
    expect((screen.getByLabelText('request') as HTMLInputElement).value).toBe('half a request')
    expect(localStorage.getItem('linesight.lang')).toBe('ta')
    expect(document.documentElement.lang).toBe('ta')
    expect(screen.getByText('தமிழ்').getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByText('English'))
    expect(screen.getByRole('heading').textContent).toBe('Workflows')
  })
})

describe('workflowSteps', () => {
  const workflow = (over: Partial<Workflow['workflow']>): Workflow => ({
    id: 'wf',
    request: '',
    summary: 'When: every day at 08:00.\nIf: always.',
    warnings: [],
    status: 'draft',
    created_at: '',
    workflow: { name: '', description: '', trigger: { type: 'schedule', time: '08:00', days: ['mon'] }, conditions: [], actions: [{ tool: 'hold_batch' }], needs_approval: true, ...over },
  })
  const text = (wf: Workflow, lang: 'en' | 'si' | 'ta') => workflowSteps(wf, lang).map((s) => s.text).join('\n')

  it('shows the server summary in English', () => {
    expect(workflowSteps(workflow({}), 'en')).toEqual([{ label: 'When', text: 'every day at 08:00.' }, { label: 'If', text: 'always.' }])
  })

  it.each(['si', 'ta'] as const)('says the same numbers, line and hours in %s', (lang) => {
    const out = text(
      workflow({
        trigger: { type: 'event', event: 'inspection.completed' },
        conditions: [
          { metric: 'defect_rate', op: '>', value: 3, line_id: 'L2', hours: 4 },
          { metric: 'repeat_defect', op: '>=', value: 5 },
        ],
        match: 'any',
        actions: [{ tool: 'send_alert', to_role: 'supervisor' }, { tool: 'create_ticket' }],
      }),
      lang,
    )
    for (const part of ['L2', '3%', '4', '5']) expect(out).toContain(part)
    expect(out).toContain(lang === 'si' ? ' හෝ ' : ' அல்லது ')
  })

  it.each(['si', 'ta'] as const)('has words for everything a workflow can hold, in %s', (lang) => {
    const english = workflow({}).summary.split(': ')[1].split('\n')[0]
    for (const tool of ['send_report', 'send_alert', 'send_email', 'hold_batch', 'create_ticket', 'find_cause', 'rebalance_line', 'check_shipments', 'schedule_time_studies'])
      for (const to_role of ['manager', 'supervisor', 'inspector', 'engineer', 'merchandiser', 'maintenance'])
        expect(text(workflow({ actions: [{ tool, to_role, days: 2 }] }), lang)).not.toContain(english)
    for (const event of ['inspection.completed', 'batch.measured', 'output.logged', 'style.started']) expect(text(workflow({ trigger: { type: 'event', event } }), lang)).not.toContain(english)
    for (const op of ['>', '>=', '<', '<=', '==', '!='])
      for (const metric of ['defect_rate', 'batch_pass_rate', 'output_vs_target']) expect(text(workflow({ conditions: [{ metric, op, value: 1 }] }), lang)).not.toContain(english)
    for (const status of ['pass', 'fail', 'check_by_hand']) expect(text(workflow({ conditions: [{ metric: 'batch_status', op: '==', status }] }), lang)).not.toContain(english)
  })

  it('falls back to the server summary for something it has no words for', () => {
    expect(workflowSteps(workflow({ actions: [{ tool: 'new_tool' }] }), 'ta')[0].label).toBe('When')
  })
})
