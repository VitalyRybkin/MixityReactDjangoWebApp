import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { emptyItem } from '../utils/additionalServices.constants.js'
import AdditionalServiceItems from './AdditionalServiceItems.jsx'

vi.mock('../../../pages/auth/context/useAuth.js', () => ({
    useAuth: () => ({ hasPermission: () => false }),
}))
vi.mock('../utils/additionalServices.serviceCatalog.js', () => ({
    useAdditionalTransportServices: () => ({}),
    useCreateAdditionalTransportService: () => ({}),
}))

function Specification({ disabled }) {
    const [items, setItems] = useState(() => [emptyItem()])

    return (
        <AdditionalServiceItems
            items={items}
            onAdd={() => setItems((current) => [...current, emptyItem()])}
            onRemove={(id) => setItems((current) => current.filter((item) => item.localId !== id))}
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

const plainMoney = (value) => String(value).replace(/[\s\u00a0\u202f]/g, '').replace(',', '.')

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

describe('transport rebilling field', () => {
    it('fills from expenses, preserves manually edited amounts and resets on uncheck', async () => {
        await act(async () => root.render(<Specification />))
        const checkbox = inputFor('Перевыставить')
        const amount = inputFor('К перевыставлению, ₽')
        const quantity = inputFor('Кол-во')
        const cost = inputFor('Цена')

        expect(checkbox.checked).toBe(false)
        expect(amount.disabled).toBe(true)
        await changeValue(quantity, '2')
        await changeValue(cost, '1.00')

        await act(async () => checkbox.click())
        expect(checkbox.checked).toBe(true)
        expect(amount.disabled).toBe(false)
        expect(plainMoney(amount.value)).toBe('2.00')

        await changeValue(quantity, '3')
        expect(plainMoney(amount.value)).toBe('2.00')
        await changeValue(amount, '9.75')
        await changeValue(quantity, '4')
        await changeValue(cost, '2.25')
        expect(plainMoney(amount.value)).toBe('9.75')

        await act(async () => checkbox.click())
        expect(checkbox.checked).toBe(false)
        expect(amount.disabled).toBe(true)
        expect(plainMoney(amount.value)).toBe('0.00')

        await act(async () => checkbox.click())
        expect(checkbox.checked).toBe(true)
        expect(plainMoney(amount.value)).toBe('9.00')

        await act(async () => root.render(<Specification disabled />))
        expect(checkbox.checked).toBe(true)
        expect(checkbox.disabled).toBe(true)
        expect(amount.disabled).toBe(true)
        expect(plainMoney(amount.value)).toBe('9.00')
    })

    it('allows positive manual customer charge at zero quantity', async () => {
        await act(async () => root.render(<Specification />))
        const checkbox = inputFor('Перевыставить')
        const amount = inputFor('К перевыставлению, ₽')
        await changeValue(inputFor('Кол-во'), '0')
        await changeValue(inputFor('Цена'), '15.00')
        await act(async () => checkbox.click())
        expect(plainMoney(amount.value)).toBe('0.00')
        await changeValue(amount, '125.50')
        expect(plainMoney(amount.value)).toBe('125.50')
        expect(checkbox.checked).toBe(true)
    })
})
