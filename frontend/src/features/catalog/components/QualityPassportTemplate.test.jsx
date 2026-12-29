import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { afterEach, expect, it } from 'vitest'

import QualityPassportTemplate from './QualityPassportTemplate.jsx'

const note = 'На основании периодических испытаний.'
let root

function renderPassport(specifications, specification_footnote = null) {
    const container = document.createElement('div')
    root = createRoot(container)
    const passport = {
        number: 12,
        product: { title: 'Смесь', is_piece_based: true, product_unit: { value: 25 } },
        issue_date: '2027-01-15',
        production_date: '2027-01-14',
        quantity: '3.000',
        batch_number: '29.000',
        specifications,
        specification_footnote,
    }
    act(() => root.render(<QualityPassportTemplate passport={passport} sealSrc="seal.png" />))
    return container
}

afterEach(() => act(() => root.unmount()))

const cells = (row) => [...row.cells].map((cell) => cell.textContent)

it('keeps both header fields out of the numbered results and shows a single note before the seal', () => {
    const page = renderPassport(
        [
            { name: ' Условное обозначение ', value: 'СМЕСЬ ГОСТ 123', passport_footnote: true },
            {
                name: 'Влажность',
                unit_display: '%',
                value: 'Не более 0,5',
                passport_value: '0,40',
                passport_footnote: true,
            },
            { name: 'ТУ', value: 'ТУ 456' },
            { name: 'Скрыто', to_passport: false, value: 'Секрет' },
            {
                name: 'Поглощение',
                unit_display: 'кг/(м²·мин⁰·⁵)',
                value: '0,30',
                passport_value: 0,
                passport_footnote: true,
            },
            { name: 'Морозостойкость', value: 'Fкз25', passport_value: 'F50', web_footnote: true },
        ],
        note,
    )
    expect(cells(page.querySelector('thead tr'))).toEqual(['№ п/п', 'Параметры', 'Норма', 'Фактические значения'])
    expect([...page.querySelectorAll('tbody tr')].map(cells)).toEqual([
        ['1', 'Влажность, %*', 'Не более 0,5', '0,40'],
        ['2', 'Поглощение, кг/(м²·мин⁰·⁵)*', '0,30', '0'],
        ['3', 'Морозостойкость', 'Fкз25', 'F50'],
    ])
    expect(page.querySelector('.qp-designation').textContent).toBe('Смесь')
    expect(page.querySelector('.qp-standard').textContent).toBe('ГОСТ 123')
    expect(page.querySelector('.qp-technical-conditions').textContent).toBe('ТУ 456')
    expect(page.querySelectorAll('.qp-footnote')).toHaveLength(1)
    expect(page.querySelector('table + .qp-footnote').textContent).toBe('* ' + note)
    const footer = page.querySelector('.qp-footnote + .qp-signature')
    expect(footer.textContent).toContain('Главный технолог')
    expect(footer.textContent).toContain('Мишенькин Е. А.')
    expect(footer.querySelector('img').getAttribute('src')).toBe('seal.png')
    expect([...page.querySelectorAll('dd')].map((dd) => dd.textContent)).toEqual([
        '29.000',
        '14.01.2027',
        '3 т',
        '25 кг',
    ])
})

it('handles legacy rows, blank results and numeric or string zeros without copying norms', () => {
    const page = renderPassport([
        { name: 'Цвет', value: 'Белый' },
        ...[null, '', '  ', 0, '0', '0,40'].map((passport_value) => ({
            name: 'Параметр',
            value: '170±20',
            passport_value,
        })),
    ])
    const rows = [...page.querySelectorAll('tbody tr')].map(cells)
    expect(rows[0]).toEqual(['1', 'Цвет', 'Белый', '—'])
    expect(rows.map((row) => row[3])).toEqual(['—', '—', '—', '—', '0', '0', '0,40'])
    expect(page.querySelector('.qp-footnote')).toBeNull()
})

it('ignores a stale note when only hidden or header rows are marked', () => {
    const page = renderPassport(
        [
            { name: 'ТУ', value: '123', passport_footnote: true },
            { name: 'Скрыто', to_passport: false, passport_footnote: true },
            { name: 'Цвет', value: 'Белый', web_footnote: true },
        ],
        note,
    )
    expect(page.textContent).not.toContain('*')
    expect(page.textContent).not.toContain(note)
})

it('merges three columns, preserves explicit results and avoids repeated values, units and separators', () => {
    const page = renderPassport(
        [
            { name: 'Активность', value: 'не более 370 Бк/кг', unit_display: 'Бк/кг', passport_full_width: true },
            {
                name: 'Срок хранения —',
                value: '12',
                unit_display: 'мес.',
                passport_full_width: true,
                passport_footnote: true,
            },
            { name: 'Цвет — Белый', value: 'Белый', passport_value: 'Серый', passport_full_width: true },
            { name: 'Прочность', value: '2,0', unit_display: 'МПа', passport_value: '2,3' },
        ],
        note,
    )
    const rows = [...page.querySelectorAll('tbody tr')]
    expect(rows.map(cells)).toEqual([
        ['1', 'Активность не более 370 Бк/кг'],
        ['2', 'Срок хранения — 12 мес.*'],
        ['3', 'Цвет — Белый (фактически: Серый)'],
        ['4', 'Прочность, МПа', '2,0', '2,3'],
    ])
    expect(page.querySelectorAll('td[colspan="3"]')).toHaveLength(3)
    expect(page.querySelector('.qp-footnote').textContent).toBe('* ' + note)
})

it.each([
    ['Срок хранения — 12 мес.', '12', 'мес.', 'Срок хранения — 12 мес.'],
    ['Срок хранения, мес.', '12 мес.', 'мес.', 'Срок хранения — 12 мес.'],
    ['Срок хранения —', '— 12', 'мес.', 'Срок хранения — 12 мес.'],
    ['Параметр 25', '5', 'мм', 'Параметр 25 — 5 мм'],
])('combines "%s" and "%s" without losing a distinct result', (name, value, unit_display, expected) => {
    const page = renderPassport([{ name, value, unit_display, passport_full_width: true, passport_value: 0 }])
    expect(page.querySelector('td[colspan="3"]').textContent).toBe(expected + ' (фактически: 0)')
})
