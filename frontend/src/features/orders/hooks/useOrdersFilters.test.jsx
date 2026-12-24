import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { afterEach, beforeEach, expect, it } from 'vitest'

import DateRangeFields from '../../../components/DateRangeFields.jsx'

import { useOrdersFilters } from './useOrdersFilters.js'

const storageKey = 'test-orders-filters'
const defaults = { dateFrom: '2026-11-01', dateTo: '2026-11-19', selectedPreset: 'thisMonth' }
let root
let container
let filters

function FilterHarness() {
    filters = useOrdersFilters(storageKey, defaults)
    return (
        <DateRangeFields
            filters={filters.draftFilters}
            onChange={filters.handleDraftFilterChange}
            onDateBlur={filters.handleDateBlur}
        />
    )
}

const changeDate = async (input, value) => {
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
}

const blurDate = (input) => act(async () => {
    input.dispatchEvent(new FocusEvent('focusout', { bubbles: true }))
})

beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    localStorage.removeItem(storageKey)
})

it('clamps the edited field on blur and accepts subsequent valid edits to both dates', async () => {
    await act(async () => root.render(<FilterHarness />))
    const from = container.querySelector('#date-from')
    const to = container.querySelector('#date-to')

    await changeDate(to, '2026-10-19')
    expect(to.value).toBe('2026-10-19')
    await blurDate(to)
    expect(to.value).toBe('2026-11-01')

    await changeDate(to, '2026-11-25')
    await blurDate(to)
    expect(to.value).toBe('2026-11-25')

    await changeDate(from, '2026-11-26')
    expect(from.value).toBe('2026-11-26')
    await blurDate(from)
    expect(from.value).toBe('2026-11-25')

    await changeDate(from, '2026-11-22')
    await blurDate(from)
    expect(from.value).toBe('2026-11-22')
    expect(filters.formattedFilters.dateFrom).toBe('2026-11-01')

    await act(async () => filters.applyFilters())

    expect(filters.formattedFilters).toEqual({ dateFrom: '2026-11-22', dateTo: '2026-11-25', selectedPreset: null })
    expect(JSON.parse(localStorage.getItem(storageKey))).toEqual(filters.draftFilters)
})

it('corrects a saved reversed range and allows a date to be cleared', async () => {
    localStorage.setItem(storageKey, JSON.stringify({ ...defaults, dateFrom: '2026-11-20' }))
    await act(async () => root.render(<FilterHarness />))

    expect(filters.formattedFilters).toEqual({ dateFrom: '2026-11-19', dateTo: '2026-11-19', selectedPreset: null })
    expect(filters.draftFilters).toEqual(filters.formattedFilters)

    await act(async () => filters.handleDraftFilterChange('dateTo', ''))
    await act(async () => filters.handleDraftFilterChange('dateFrom', '2026-11-20'))
    expect(filters.draftFilters).toMatchObject({ dateFrom: '2026-11-20', dateTo: '' })
})

it('clamps the most recently edited date when applying the range before blur', async () => {
    await act(async () => root.render(<FilterHarness />))
    await changeDate(container.querySelector('#date-to'), '2026-10-31')
    await act(async () => filters.applyFilters())

    expect(filters.formattedFilters).toEqual({ dateFrom: '2026-11-01', dateTo: '2026-11-01', selectedPreset: null })
    expect(filters.draftFilters).toEqual(filters.formattedFilters)
})

it('refreshes only the end date on opening and keeps the edited period on reset', async () => {
    localStorage.setItem(storageKey, JSON.stringify({
        dateFrom: '2026-10-01', dateTo: '2026-10-31', selectedPreset: 'lastMonth',
    }))
    await act(async () => root.render(<FilterHarness />))
    expect(filters.formattedFilters).toEqual({ dateFrom: '2026-10-01', dateTo: '2026-11-19', selectedPreset: null })
    expect(filters.draftFilters).toEqual(filters.formattedFilters)

    await changeDate(container.querySelector('#date-from'), '2026-10-12')
    await changeDate(container.querySelector('#date-to'), '2026-10-20')
    await act(async () => filters.handleDraftFilterChange('customerId', 7))
    await act(async () => filters.resetFilters())
    expect(filters.formattedFilters).toEqual({ dateFrom: '2026-10-12', dateTo: '2026-10-20', selectedPreset: null })
    expect(filters.draftFilters).toEqual(filters.formattedFilters)
    expect(JSON.parse(localStorage.getItem(storageKey))).toEqual(filters.formattedFilters)
})
