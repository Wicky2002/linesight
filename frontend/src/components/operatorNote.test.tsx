// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { OperatorNote } from './OperatorNote'
import { NOTE_LANGUAGES, defectsToTell, operatorNote } from '../modules/operatorNote'
import { DEFECT_LABELS, normalizeInspection, type Defect, type Inspection } from '../modules/quality'

afterEach(cleanup)

const defect = (type: string, severity = 'major') => ({ type, severity }) as Defect
const piece = (over: Partial<Inspection>) => normalizeInspection({ id: 'in-1', ...over })
const review = (true_result: 'pass' | 'fail', true_defects: string[]) => ({ true_result, true_defects, agreed: false, by: 'u', at: '' })

describe('defectsToTell', () => {
  it('leaves out minor defects when there is a serious one, repeats, and more than two', () => {
    expect(defectsToTell(piece({ defects: [defect('stain', 'minor'), defect('loose_threads')] }))).toEqual(['loose_threads'])
    expect(defectsToTell(piece({ defects: [defect('stain', 'minor')] }))).toEqual(['stain'])
    expect(defectsToTell(piece({ defects: ['stain', 'stain', 'other', 'loose_threads'].map((t) => defect(t)) }))).toEqual(['stain', 'other'])
  })

  it('follows the inspector over the AI', () => {
    const defects = [defect('stain')]
    expect(defectsToTell(piece({ defects, review: review('pass', []) }))).toEqual([])
    expect(defectsToTell(piece({ defects, review: review('fail', ['loose_threads']) }))).toEqual(['loose_threads'])
    expect(defectsToTell(piece({ defects, review: review('fail', []) }))).toEqual(['stain'])
  })
})

describe('operatorNote', () => {
  const scripts = { si: /[\u0D80-\u0DFF]/, ta: /[\u0B80-\u0BFF]/, en: /[a-z]/ }
  it.each(NOTE_LANGUAGES.map((l) => l.value))('has its own words for every defect in %s', (language) => {
    const notes = Object.keys(DEFECT_LABELS).map((t) => operatorNote(piece({ defects: [defect(t)] }), null, language))
    expect(new Set(notes).size).toBe(Object.keys(DEFECT_LABELS).length)
    for (const note of notes) expect(note).toMatch(scripts[language])
  })

  it('names the step only when it is known', () => {
    const p = piece({ defects: [defect('skipped_stitches'), defect('stain')] })
    expect(operatorNote(p, 'Side seam', 'en')).toMatch(/^At the “Side seam” step we found skipped or uneven stitches and a stain\. Please check the needle/)
    expect(operatorNote(p, null, 'en')).toMatch(/^We found skipped/)
    expect(operatorNote(p, 'Side seam', 'si')).toContain('Side seam')
  })
})

describe('OperatorNote', () => {
  it('shows the note in the language asked for, and its meaning in English', () => {
    const p = piece({ defects: [defect('stain')] })
    render(<OperatorNote inspection={p} step="Hem" />)
    fireEvent.click(screen.getByText('සිංහල'))
    expect(screen.getByText(operatorNote(p, 'Hem', 'si')!).getAttribute('lang')).toBe('si')
    expect(screen.getByText(/In English: At the “Hem” step we found a stain/)).toBeTruthy()
  })

  it('is not there for a good piece', () => {
    const { container } = render(<OperatorNote inspection={piece({})} step={null} />)
    expect(container.innerHTML).toBe('')
  })
})
