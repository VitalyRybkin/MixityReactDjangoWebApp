import { describe, expect, it } from 'vitest'

import {
    costInCents,
    formatCents,
    formTotals,
    previewTotals,
    toForm,
    toPayload,
    validateForm,
} from './additionalServices.logic.js'

const row = (overrides = {}) => ({
    name: 'Манипулятор',
    transport_service: '4',
    quantity: '0,5',
    cost_per_unit: '1.01',
    rebill_amount: '2.00',
    is_rebillable: true,
    ...overrides,
})

const form = (overrides = {}) => ({
    service_date: '2026-11-25',
    direction: 'site_work',
    status: 'open',
    customerId: '1',
    construction_object: '2',
    rental_contract: '8',
    carrier: '3',
    description: '',
    items: [row()],
    ...overrides,
})

const saved = {
    ...form(),
    id: 91,
    customer: 1,
    construction_object: 2,
    rental_contract: 8,
    carrier: 3,
    carrier_name: 'Транспорт Север',
    items: [{ id: 17, sort_order: 0, ...row({ transport_service: 4, quantity: '0.500' }) }],
    totals: { cost: '0.51', charge: '2.00', margin: '1.49' },
}

describe('Additional Services form and financial logic', () => {
    it.each(['0', '0.00', '0,5', '1', '1.5', '.5', '1,5000'])('accepts quantity %s exactly', (quantity) => {
        const state = form({ items: [row({ quantity })] })
        expect(validateForm(state)).toEqual([])
        expect(Number(toPayload(state).items[0].quantity)).toBe(Number(quantity.replace(',', '.')))
    })

    it.each(['', '-0.1', '0.01', '1,05', '0.500001', '10000000'])('rejects invalid quantity %s', (quantity) => {
        expect(validateForm(form({ items: [row({ quantity })] })).join(' ')).toContain('с шагом 0,1')
    })

    it('sums half-up rounded line expenses with independent customer charges', () => {
        const totals = previewTotals([row(), row(), row({ quantity: '0', rebill_amount: '10.75' })])
        expect(totals).toEqual({ cost: 102n, charge: 1475n, margin: 1373n })
        expect(formatCents(totals.margin)).toBe('13,73 ₽')
        expect(costInCents(row({ quantity: '9999999.9', cost_per_unit: '9999999999.99' })))
            .toBe(9999999899990000000n)
    })

    it('preserves the full decimal range of customer charges including zero and resets unchecked amounts', () => {
        const item = row({ rebill_amount: '90071992547409925,01' })
        const state = form({ items: [item] })
        expect(validateForm(state)).toEqual([])
        expect(toPayload(state).items[0].rebill_amount).toBe('90071992547409925.01')
        expect(previewTotals(state.items).charge).toBe(9007199254740992501n)

        for (const invalid of ['-1', '0.001', '100000000000000000.00', '']) {
            expect(validateForm(form({ items: [row({ rebill_amount: invalid })] }))).not.toEqual([])
        }
        expect(validateForm(form({ items: [row({ rebill_amount: '0' })] }))).toEqual([])
        const unchecked = form({ items: [row({ is_rebillable: false, rebill_amount: '30.00' })] })
        expect(validateForm(unchecked)).toEqual([])
        expect(toPayload(unchecked).items[0]).toMatchObject({ is_rebillable: false, rebill_amount: '0.00' })
    })

    it('preserves server decimal text and stable row identities on an unchanged specification PATCH', () => {
        const state = toForm(saved)
        expect(state.carrier).toBe('3')
        expect(state.items[0]).toMatchObject({
            localId: 'existing-17', quantity: '0.500', cost_per_unit: '1.01', rebill_amount: '2.00',
        })

        const payload = toPayload({
            ...state,
            description: 'Перенести силос',
            items: [row({ localId: 'existing-17', quantity: '0,5', rebill_amount: '2' })],
        }, saved)
        expect(payload).not.toHaveProperty('construction_object')
        expect(payload).not.toHaveProperty('rental_contract')
        expect(payload).not.toHaveProperty('carrier')
        expect(payload).not.toHaveProperty('items')
        expect(payload.description).toBe('Перенести силос')
    })

    it('uses the saved financial totals until the specification changes', () => {
        const historical = {
            ...saved,
            items: [{ ...saved.items[0], quantity: '0.125' }],
            totals: { cost: '0.13', charge: '2.00', margin: '1.87' },
        }
        const state = toForm(historical)
        expect(validateForm({ ...state, description: 'Уточнение' }, historical)).toEqual([])
        expect(toPayload({ ...state, description: 'Уточнение' }, historical)).not.toHaveProperty('items')
        expect(formTotals(state.items, historical)).toEqual({ cost: 13n, charge: 200n, margin: 187n })

        const changedAmount = [{ ...state.items[0], rebill_amount: '3.00' }]
        expect(validateForm({ ...state, items: changedAmount }, historical).join(' ')).toContain('с шагом 0,1')

        const edited = [{ ...state.items[0], quantity: '0' }]
        expect(formTotals(edited, historical)).toEqual({ cost: 0n, charge: 200n, margin: 200n })
    })
})
