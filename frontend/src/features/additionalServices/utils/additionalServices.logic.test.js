import { describe, expect, it } from 'vitest'

import {
    costInCents,
    formatCents,
    makeParams,
    previewTotals,
    toForm,
    toPayload,
    validateForm,
} from './additionalServices.logic.js'

const row = (overrides = {}) => ({
    category: 'transport',
    name: 'Манипулятор',
    quantity: '0.333',
    cost_per_unit: '1.00',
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
    providerType: 'carrier',
    providerId: '3',
    description: '',
    items: [row()],
    ...overrides,
})

describe('additional services form and filter helpers', () => {
    it('supports grouped multi-select and exact service type filtering', () => {
        expect(
            makeParams(
                {
                    directions: ['delivery', 'site_work'],
                    providers: ['carrier'],
                    types: ['site_work_carrier'],
                    compositions: ['transport_only', 'both'],
                    itemName: 'манипулятор',
                },
                3,
            ),
        ).toMatchObject({
            page: 3,
            direction: 'delivery,site_work',
            provider_type: 'carrier',
            service_type: 'site_work_carrier',
            composition: 'both,transport_only',
            item_name: 'манипулятор',
        })
    })

    it('rounds expenses per row and adds customer amounts directly', () => {
        const totals = previewTotals([row(), row()])
        expect(totals.cost).toBe(66n)
        expect(totals.charge).toBe(400n)
        expect(totals.margin).toBe(334n)
        expect(formatCents(totals.margin)).toBe('3,34 ₽')
        expect(costInCents(row({ quantity: '2.005' }))).toBe(201n)
    })

    it('keeps specialist and transport financial totals separate', () => {
        const totals = previewTotals([
            row({ quantity: '2.000', cost_per_unit: '1000.00', rebill_amount: '1500.00' }),
            row({
                category: 'specialist',
                quantity: '3.000',
                cost_per_unit: '400.00',
                rebill_amount: '600.00',
            }),
            row({
                category: 'specialist',
                quantity: '2.000',
                cost_per_unit: '400.00',
                rebill_amount: '600.00',
                is_rebillable: false,
            }),
        ])
        expect(totals).toEqual({
            cost: 400000n,
            charge: 210000n,
            margin: -190000n,
            by_category: {
                transport: { cost: 200000n, charge: 150000n, margin: -50000n },
                specialist: { cost: 200000n, charge: 60000n, margin: -140000n },
            },
        })
    })

    it.each(['transport', 'specialist'])('validates and serializes %s line amounts', (category) => {
        const item = row({ category, transport_service: '4', quantity: '2.000', rebill_amount: '90071992547409925,01' })
        const state = form({ providerType: 'repair_company', items: [item] })
        expect(validateForm(state)).toEqual([])
        expect(toPayload(state).items[0]).toMatchObject({ rebill_amount: '90071992547409925.01' })
        expect(previewTotals(state.items).charge).toBe(9007199254740992501n)

        for (const invalid of ['-1', '0.001', '100000000000000000.00', '']) {
            expect(validateForm({ ...state, items: [{ ...item, rebill_amount: invalid }] })).not.toEqual([])
        }

        const zero = { ...state, items: [{ ...item, rebill_amount: '0' }] }
        expect(validateForm(zero)).toEqual([])
        const unchecked = { ...state, items: [{ ...item, is_rebillable: false, rebill_amount: '' }] }
        expect(validateForm(unchecked)).toEqual([])
        expect(toPayload(unchecked).items[0]).toMatchObject({ is_rebillable: false, rebill_amount: '0.00' })
    })

    it('keeps migrated amounts and historical names when editing quantities', () => {
        const original = {
            id: 91,
            customer: 1,
            construction_object: 2,
            rental_contract: 8,
            repair_company: 3,
            status: 'open',
            direction: 'site_work',
            service_date: '2026-11-25',
            items: [
                { ...row({ id: 1, name: 'Прежний транспорт', quantity: '3.000', rebill_amount: '56.78' }) },
                { ...row({ id: 2, category: 'specialist', name: 'Прежний специалист', service: 5, rebill_amount: '12.34' }) },
            ],
        }
        const state = toForm(original)
        expect(state.items.map((item) => item.rebill_amount)).toEqual(['56.78', '12.34'])
        state.items[0].quantity = '5.000'
        expect(validateForm(state)).toEqual([])
        expect(toPayload(state, original).items).toEqual([
            expect.objectContaining({ name: 'Прежний транспорт', quantity: '5.000', rebill_amount: '56.78' }),
            expect.objectContaining({ name: 'Прежний специалист', service: 5, rebill_amount: '12.34' }),
        ])
    })

    it('rejects specialist rows with Carrier, but does not silently delete them', () => {
        const state = form({ items: [row({ category: 'specialist' })] })
        expect(validateForm(state).join(' ')).toMatch(/Перевозчик/)
        expect(toPayload(state).items).toHaveLength(1)
    })

    it('requires transport for delivery and return even when RepairCompany supplies the work', () => {
        for (const direction of ['delivery', 'return']) {
            const state = form({ providerType: 'repair_company', direction, items: [row({ category: 'specialist' })] })
            expect(validateForm(state).join(' ')).toMatch(/транспортная позиция/)
        }
    })

    it('allows specialist-only site work by RepairCompany', () => {
        expect(
            validateForm(form({ providerType: 'repair_company', items: [row({ category: 'specialist' })] })),
        ).toEqual([])
    })

    it('keeps a selected archived object and contract when only the description changes', () => {
        const original = {
            id: 91,
            customer: 5,
            construction_object: 45,
            rental_contract: 9,
            carrier: 7,
            repair_company: null,
            status: 'open',
            direction: 'site_work',
            service_date: '2026-11-25',
            description: '',
            items: [{ id: 19, ...row() }],
        }
        const patch = toPayload({ ...toForm(original), description: 'Перенести силос' }, original)
        expect(patch.construction_object).toBeUndefined()
        expect(patch.rental_contract).toBeUndefined()
        expect(patch.items).toBeUndefined()
        expect(patch.description).toBe('Перенести силос')
    })

    it('sends specialist row removal when changing RepairCompany to Carrier', () => {
        const original = {
            customer: 1,
            construction_object: 2,
            rental_contract: 8,
            carrier: null,
            repair_company: 4,
            status: 'open',
            direction: 'site_work',
            service_date: '2026-11-25',
            description: '',
            items: [{ id: 19, ...row({ category: 'specialist' }) }],
        }
        const next = {
            ...toForm(original),
            providerType: 'carrier',
            providerId: '3',
            items: [row({ transport_service: '77' })],
        }
        const patch = toPayload(next, original)
        expect(patch.carrier).toBe(3)
        expect(patch.repair_company).toBeNull()
        expect(patch.items).toEqual([expect.objectContaining({ category: 'transport' })])
        expect(validateForm(next)).toEqual([])
    })

    it('does not replace unchanged specification or archived relations on PATCH', () => {
        const original = {
            construction_object: 2,
            rental_contract: 8,
            carrier: 3,
            repair_company: null,
            status: 'open',
            direction: 'site_work',
            service_date: '2026-11-25',
            description: '',
            customer: 1,
            items: [{ id: 12, ...row() }],
        }
        const current = toForm(original)
        const patch = toPayload({ ...current, status: 'closed' }, original)
        expect(patch.items).toBeUndefined()
        expect(patch.construction_object).toBeUndefined()
        expect(patch.rental_contract).toBeUndefined()
        expect(patch.carrier).toBeUndefined()
        expect(patch.repair_company).toBeUndefined()
        expect(patch.status).toBe('closed')
    })
})
