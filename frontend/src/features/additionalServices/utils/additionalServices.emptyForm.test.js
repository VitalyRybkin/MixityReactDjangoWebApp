import { describe, expect, it } from 'vitest'

import { emptyForm, emptyItem } from './additionalServices.constants.js'
import { validateForm } from './additionalServices.logic.js'

describe('additional services initial specification', () => {
    it('starts without any transport rows', () => {
        const form = emptyForm()
        expect(form.items).toEqual([])
    })

    it('creates only a transport item with no obsolete category or specialist fields', () => {
        const transport = emptyItem()
        expect(transport).toMatchObject({
            name: '',
            transport_service: '',
            quantity: '',
            cost_per_unit: '',
            is_rebillable: false,
            rebill_amount: '0.00',
        })
        expect(transport).not.toHaveProperty('category')
        expect(transport).not.toHaveProperty('service')
        expect(emptyForm()).toMatchObject({ carrier: '', items: [] })
    })

    it('still requires at least one item on submission', () => {
        expect(validateForm(emptyForm())).toContain('Добавьте хотя бы одну позицию.')
    })
})
