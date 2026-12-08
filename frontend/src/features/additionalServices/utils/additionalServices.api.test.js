import { beforeEach, describe, expect, it, vi } from 'vitest'

import api from '../../../api.js'

import {
    additionalServicePaths,
    createAdditionalService,
    getAdditionalServiceCarriers,
    updateAdditionalService,
} from './additionalServices.api.js'
import { toForm, toPayload } from './additionalServices.logic.js'
import {
    createAdditionalTransportService,
    fetchAdditionalTransportServices,
} from './additionalServices.serviceCatalog.js'

vi.mock('../../../api.js', () => ({
    default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn() },
}))

const saved = {
    id: 20,
    service_date: '2026-11-27',
    closing_date: null,
    status: 'open',
    direction: 'return',
    customer: 5,
    customer_name: 'ООО Заказчик',
    construction_object: 10,
    object_name: 'Объект А',
    rental_contract: 8,
    carrier: 4,
    carrier_name: 'Транспорт Север',
    description: '',
    items: [
        {
            id: 30,
            name: 'Манипулятор',
            transport_service: 15,
            quantity: '0.000',
            cost_per_unit: '100.00',
            rebill_amount: '150.00',
            is_rebillable: true,
            sort_order: 0,
        },
    ],
    totals: { cost: '0.00', charge: '150.00', margin: '150.00' },
}

const expectedPayload = {
    service_date: '2026-11-27',
    closing_date: null,
    status: 'open',
    direction: 'return',
    construction_object: 10,
    rental_contract: 8,
    carrier: 4,
    description: '',
    items: [
        {
            name: 'Манипулятор',
            transport_service: 15,
            quantity: '0',
            cost_per_unit: '100.00',
            rebill_amount: '150.00',
            is_rebillable: true,
        },
    ],
}

beforeEach(() => vi.resetAllMocks())

describe('Additional Services carrier and transport API', () => {
    it('loads carriers without a provider type and loads and creates transport catalog entries', async () => {
        const carriers = [{ id: 4, name: 'Транспорт Север' }]
        const services = [{ id: 15, name: 'Манипулятор', is_active: true }]
        const newService = { id: 16, name: 'Автокран', is_active: true }
        const transportUrl = '/api/additional_services/transport-services/'
        api.get.mockResolvedValueOnce({ data: carriers }).mockResolvedValueOnce({ data: services })
        api.post.mockResolvedValueOnce({ data: newService })

        await expect(getAdditionalServiceCarriers()).resolves.toEqual(carriers)
        await expect(fetchAdditionalTransportServices()).resolves.toEqual(services)
        await expect(createAdditionalTransportService(newService.name)).resolves.toEqual(newService)

        expect(api.get.mock.calls).toEqual([[additionalServicePaths.carriers], [transportUrl]])
        expect(api.post).toHaveBeenCalledExactlyOnceWith(transportUrl, { name: newService.name })
    })

    it('sends full carrier and transport data on POST and PUT and returns saved totals', async () => {
        const payload = toPayload(toForm(saved))
        expect(payload).toEqual(expectedPayload)
        api.post.mockResolvedValueOnce({ data: saved })
        api.put.mockResolvedValueOnce({ data: saved })

        await expect(createAdditionalService(payload)).resolves.toEqual(saved)
        await expect(updateAdditionalService({ id: 20, payload, method: 'put' })).resolves.toEqual(saved)
        expect(api.post).toHaveBeenCalledExactlyOnceWith(additionalServicePaths.list, expectedPayload)
        expect(api.put).toHaveBeenCalledExactlyOnceWith(additionalServicePaths.detail(20), expectedPayload)
        expect(api.patch).not.toHaveBeenCalled()
    })

    it('omits unchanged relations on PATCH and includes a changed carrier and transport specification', async () => {
        const form = toForm(saved)
        const payload = toPayload(
            {
                ...form,
                carrier: '9',
                items: [{ ...form.items[0], quantity: '1,5' }],
            },
            saved,
        )
        const updated = {
            ...saved,
            carrier: 9,
            carrier_name: 'Транспорт Юг',
            items: [{ ...saved.items[0], id: 31, quantity: '1.500' }],
            totals: { cost: '150.00', charge: '150.00', margin: '0.00' },
        }
        api.patch.mockResolvedValueOnce({ data: updated })

        await expect(updateAdditionalService({ id: 20, payload })).resolves.toEqual(updated)
        expect(api.patch).toHaveBeenCalledExactlyOnceWith(additionalServicePaths.detail(20), {
            service_date: '2026-11-27',
            direction: 'return',
            status: 'open',
            carrier: 9,
            description: '',
            items: [{ ...expectedPayload.items[0], quantity: '1.5' }],
        })
        expect(api.put).not.toHaveBeenCalled()
    })
})
