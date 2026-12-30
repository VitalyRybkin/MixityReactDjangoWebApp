import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { afterEach, beforeEach, expect, it } from 'vitest'

import { useOrdersFilters } from '../../features/orders/hooks/useOrdersFilters.js'

import FilterSidebar from './FilterSidebar.jsx'

const defaults = { customerId: '', warehouseId: '', status: '', dateFrom: '', dateTo: '' }
const customers = [
    { id: 8, name: 'Покупатель' },
    { id: 9, name: 'Партнёр' },
]
const warehouses = [
    { id: 5, name: 'Северный склад' },
    { id: 6, name: 'Южный склад' },
]

function SidebarWithFilters() {
    const { draftFilters, handleDraftFilterChange, applyFilters, resetFilters, filters } = useOrdersFilters(
        null,
        defaults,
    )
    return (
        <>
            <FilterSidebar
                open
                customers={customers}
                warehouses={warehouses}
                draftFilters={draftFilters}
                handleDraftFilterChange={handleDraftFilterChange}
                onApply={applyFilters}
                onReset={resetFilters}
            />
            <output>{JSON.stringify(filters)}</output>
        </>
    )
}

let container
let root

beforeEach(async () => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    await act(async () => root.render(<SidebarWithFilters />))
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
})

async function selectMatch(id, search, expected) {
    const input = container.querySelector(`#${id}`)
    await act(async () => {
        input.focus()
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, search)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    const options = [...document.querySelectorAll('[role="option"]')]
    expect(options.map((option) => option.textContent)).toEqual([expected])
    await act(async () => options[0].click())
}

it('searches customers and warehouses by partial name and applies the selected IDs together', async () => {
    const applied = () => JSON.parse(container.querySelector('output').textContent)
    await selectMatch('orders-customer', 'куп', 'Покупатель')
    await selectMatch('orders-warehouse', 'юж', 'Южный склад')
    expect(applied()).toEqual(defaults)

    await act(async () => container.querySelector('[aria-label="Применить"] button').click())
    expect(applied()).toEqual({ ...defaults, customerId: 8, warehouseId: 6 })
})
