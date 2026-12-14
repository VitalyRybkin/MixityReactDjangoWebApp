import { describe, expect, it } from 'vitest'

import { emptyOrderForm } from './order.form.constants.js'
import { mapOrderToCreateForm, mapOrderToForm, toOrderPayload } from './order.form.mappers.js'

const archivedWarehouse = { id: 3, name: 'Archived warehouse' }
const activeWarehouse = { id: 4, name: 'Active warehouse' }
const resources = { warehouses: [activeWarehouse] }

describe('mapping order details for creation', () => {
    const site = { id: 8, name: 'Site' }
    const contact = { id: 9, firstName: 'Анна' }
    const customer = { id: 5, customer_objects: [site], contacts: [contact] }
    const product = { id: 10, name: 'Current product' }
    const pack = { id: 11, name: 'Bag' }
    const options = {
        ...resources,
        customers: [customer],
        clients: [{ id: 1 }],
        products: [product],
        pack_types: [pack],
    }

    it('allows only current references, the delivery window and the original decimal quantity', () => {
        const source = {
            id: 99,
            status: 'in_progress',
            client: { id: '1' },
            customer: 5,
            customer_object: { id: 8 },
            contacts: [9],
            warehouse: { id: 4, name: 'Old name' },
            delivery_from: '11:30:00',
            delivery_to: '13:00:00',
            updated_at: '2021-01-01',
            passports_with_limit_exceeded: [{ passport_id: 7 }],
            order_products: [{
                id: 321,
                product: { id: 10, name: 'Old product' },
                weight_quantity: '10000000.10',
                piece_based_quantity: null,
                pack_type: { id: 11 },
                price_at_purchase: '1.00',
                price_at_sale: '2.00',
                quality_passport: 7,
                new_quality_passport: { number: 8 },
                total: 999,
            }],
        }
        const defaults = emptyOrderForm()
        const { form, items, unavailable } = mapOrderToCreateForm(source, options)

        expect(unavailable).toEqual([])
        expect(toOrderPayload(form)).toEqual({
            ...defaults,
            client: 1,
            customer: 5,
            customer_object: 8,
            contacts: [9],
            warehouse: 4,
            delivery_date: defaults.order_date,
            delivery_from: '11:30',
            delivery_to: '13:00',
        })
        expect(form.customer).toBe(customer)
        expect(form.warehouse).toBe(activeWarehouse)
        expect(items).toStrictEqual([{
            product,
            weight_quantity: '10000000.10',
            piece_based_quantity: null,
            pack_type: pack,
        }])
    })

    it('drops inactive references and never borrows a site or contact from another customer', () => {
        const result = mapOrderToCreateForm({
            client: 1,
            customer: 5,
            customer_object: { id: 12 },
            contacts: [9, 13],
            warehouse: archivedWarehouse,
            order_products: [{ product: { id: 14 }, piece_based_quantity: 3, pack_type: { id: 15 } }],
        }, {
            ...options,
            clients: [{ id: 1, isActive: false }],
            customers: [customer, { id: 6, customer_objects: [{ id: 12 }], contacts: [{ id: 13 }] }],
        })

        expect(result.form).toMatchObject({
            client: null, warehouse: null, customer, customer_object: null, contacts: [contact],
        })
        expect(result.items).toMatchObject([{ product: null, piece_based_quantity: 3, pack_type: null }])
        expect(result.unavailable).toEqual(expect.arrayContaining([
            'поставщик №1', 'склад №3', 'объект №12', 'контакт №13', 'строка 1, товар №14', 'строка 1, упаковка №15',
        ]))
    })

    it('does not restore historical customer data when the customer is unavailable', () => {
        const source = { customer, customer_object: site, contacts: [contact], order_products: [] }
        const { form, unavailable } = mapOrderToCreateForm(source, { ...options, customers: [] })
        expect(form).toMatchObject({ customer: null, customer_object: null, contacts: [] })
        expect(unavailable).toContain('заказчик №5')
        expect(source.customer_object).toBe(site)
        expect(source.contacts).toEqual([contact])
    })
})

describe('historical warehouse references', () => {
    it.each([archivedWarehouse, 3, '3'])('preserves an archived reference from order details: %j', (warehouse) => {
        const order = { id: 10, warehouse, description: 'Original' }
        const form = mapOrderToForm(order, resources)

        expect(String(form.warehouse.id)).toBe('3')
        expect(form.warehouse.name).toBeTruthy()
        const payload = toOrderPayload({ ...form, description: 'Edited' }, order)
        expect(payload.description).toBe('Edited')
        expect(payload).not.toHaveProperty('warehouse')
        expect(order.warehouse).toBe(warehouse)
        expect(resources.warehouses).toEqual([activeWarehouse])
    })

    it('prefers the current active reference and omits its unchanged ID on PATCH', () => {
        const order = { warehouse: { id: '4', name: 'Old name' } }
        const form = mapOrderToForm(order, resources)

        expect(form.warehouse).toBe(activeWarehouse)
        expect(toOrderPayload(form, order)).not.toHaveProperty('warehouse')
    })

    it('includes a warehouse when creating an order', () => {
        expect(toOrderPayload({ warehouse: activeWarehouse }).warehouse).toBe(4)
    })

    it('serializes an explicit replacement or clear of the archived reference', () => {
        const order = { warehouse: archivedWarehouse }
        const form = mapOrderToForm(order, resources)

        expect(toOrderPayload({ ...form, warehouse: activeWarehouse }, order).warehouse).toBe(4)
        expect(toOrderPayload({ ...form, warehouse: null }, order).warehouse).toBeNull()
    })

    it('does not assign a warehouse to an order that has none', () => {
        const order = { warehouse: null }
        const form = mapOrderToForm(order, resources)

        expect(form.warehouse).toBeNull()
        expect(toOrderPayload(form, order).warehouse).toBeNull()
    })
})
