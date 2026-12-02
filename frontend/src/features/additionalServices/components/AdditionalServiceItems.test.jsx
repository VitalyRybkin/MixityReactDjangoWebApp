import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { emptyItem } from '../utils/additionalServices.constants.js'
import AdditionalServiceItems from './AdditionalServiceItems.jsx'

vi.mock('../../../pages/auth/context/useAuth.js', () => ({
    useAuth: () => ({ hasPermission: () => false }),
}))
vi.mock('../utils/additionalServices.serviceCatalog.js', () => ({
    useAdditionalRepairServices: () => ({}),
    useAdditionalTransportServices: () => ({}),
    useCreateAdditionalRepairService: () => ({}),
    useCreateAdditionalTransportService: () => ({}),
}))

function Specification({ category, disabled }) {
    const [items, setItems] = useState(() => [emptyItem(category)])

    return (
        <AdditionalServiceItems
            items={items}
            providerType={category === 'specialist' ? 'repair_company' : 'carrier'}
            onChange={(id, fields) => {
                setItems((current) => current.map((item) => (item.localId === id ? { ...item, ...fields } : item)))
            }}
            disabled={disabled}
        />
    )
}

let container
let root

beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
})

function inputFor(label) {
    const element = [...container.querySelectorAll('label')]
        .find((element) => element.textContent.replace(/\s*\*$/, '') === label)
    expect(element?.control).toBeInstanceOf(HTMLInputElement)
    return element.control
}

async function changeValue(input, value) {
    await act(async () => {
        const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
        setValue.call(input, value)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
}

describe.each(['transport', 'specialist'])('%s rebilling field', (category) => {
    it('initializes on check, preserves amounts during cost changes, and resets on uncheck', async () => {
        await act(async () => root.render(<Specification category={category} />))
        const checkbox = inputFor('Перевыставить')
        const amount = inputFor('К перевыставлению, ₽')
        const quantity = inputFor('Кол-во')
        const cost = inputFor('Цена')

        expect(checkbox.checked).toBe(false)
        expect(amount.disabled).toBe(true)
        expect(amount.value).toBe('0,00')
        await changeValue(quantity, '2.005')
        await changeValue(cost, '1.00')
        expect(amount.value).toBe('0,00')

        await act(async () => checkbox.click())
        expect(checkbox.checked).toBe(true)
        expect(amount.disabled).toBe(false)
        expect(amount.value).toBe('2,01')

        await changeValue(quantity, '3')
        expect(amount.value).toBe('2,01')
        await changeValue(amount, '1250,75')
        await changeValue(quantity, '4')
        await changeValue(cost, '2.25')
        expect(amount.value).toBe('1\u00a0250,75')
        expect(container.textContent).toContain('Заказчику: 1 250,75 ₽')

        await act(async () => checkbox.click())
        expect(checkbox.checked).toBe(false)
        expect(amount.disabled).toBe(true)
        expect(amount.value).toBe('0,00')
        expect(container.textContent).toContain('Заказчику: 0,00 ₽')

        await act(async () => checkbox.click())
        expect(checkbox.checked).toBe(true)
        expect(amount.disabled).toBe(false)
        expect(amount.value).toBe('9,00')

        await act(async () => root.render(<Specification category={category} disabled />))
        expect(checkbox.checked).toBe(true)
        expect(checkbox.disabled).toBe(true)
        expect(amount.disabled).toBe(true)
        expect(amount.value).toBe('9,00')
    })
})
