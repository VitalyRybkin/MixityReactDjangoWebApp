import { beforeEach, describe, expect, it, vi } from 'vitest'

import api from '../../../api.js'
import {
    fetchExportAdditionalServices,
    getAdditionalServices,
    unwrapList,
} from './additionalServices.api.js'
import { makeParams } from './additionalServices.logic.js'
import { additionalServiceKeys } from './additionalServices.queries.js'

vi.mock('../../../api.js', () => ({ default: { get: vi.fn() } }))

const listPath = '/api/additional_services/'
const exportPath = '/api/additional_services/export/'

beforeEach(() => vi.mocked(api.get).mockReset())

describe('additional services export', () => {
    it('sends the same filters as the list in one unpaginated request', async () => {
        const filters = {
            dateFrom: '2026-11-01',
            dateTo: '2026-11-30',
            status: 'open',
            customerId: 7,
            objectId: 3,
            rentalContractId: 6,
            directions: ['site_work', 'delivery', 'delivery'],
            providers: ['repair_company', 'carrier'],
            types: ['site_work_repair_company', 'return_carrier', 'return_carrier'],
            compositions: ['transport_only', 'both'],
            itemCategory: 'transport',
            itemName: '  доставка  ',
        }
        const originalFilters = structuredClone(filters)
        const expectedParams = {
            date_from: '2026-11-01',
            date_to: '2026-11-30',
            status: 'open',
            customer_id: 7,
            object_id: 3,
            rental_contract_id: 6,
            direction: 'delivery,site_work',
            provider_type: 'carrier,repair_company',
            service_type: 'return_carrier,site_work_repair_company',
            composition: 'both,transport_only',
            item_category: 'transport',
            item_name: 'доставка',
        }
        const rows = [{ id: 21 }, { id: 15 }]
        const page = { count: 40, results: [rows[0]] }
        vi.mocked(api.get)
            .mockResolvedValueOnce({ data: page })
            .mockResolvedValueOnce({ data: rows })

        expect(makeParams(filters, 2)).toEqual({ ...expectedParams, page: 2, page_size: 10 })
        await expect(getAdditionalServices(filters, 2)).resolves.toBe(page)
        await expect(fetchExportAdditionalServices({ ...filters, page: 2, page_size: 10 })).resolves.toEqual(rows)

        expect(api.get.mock.calls).toEqual([
            [listPath, { params: { ...expectedParams, page: 2, page_size: 10 } }],
            [exportPath, { params: expectedParams }],
        ])
        expect(filters).toEqual(originalFilters)
    })

    it('omits empty and whitespace-only filters', async () => {
        vi.mocked(api.get).mockResolvedValue({ data: [] })

        expect(makeParams()).toEqual({ page: 1, page_size: 10 })
        await expect(fetchExportAdditionalServices()).resolves.toEqual([])
        await expect(fetchExportAdditionalServices({
            dateFrom: '',
            dateTo: null,
            customerId: null,
            objectId: '',
            directions: [],
            providers: [],
            itemName: '   ',
        })).resolves.toEqual([])
        expect(api.get.mock.calls).toEqual([
            [exportPath, { params: {} }],
            [exportPath, { params: {} }],
        ])
    })

    it('accepts legacy fields and gives current UI fields precedence', async () => {
        vi.mocked(api.get).mockResolvedValue({ data: [] })

        await fetchExportAdditionalServices({
            date_from: '2026-11-01',
            direction: 'return',
            constructionObjectId: 4,
            repairCompanyId: 5,
            carrier_id: 6,
        })
        await fetchExportAdditionalServices({
            dateFrom: '2026-11-10',
            date_from: '2026-11-01',
            directions: ['delivery'],
            direction: 'return',
            objectId: 3,
            constructionObjectId: 4,
            object_id: 9,
        })
        expect(api.get.mock.calls).toEqual([
            [exportPath, {
                params: { date_from: '2026-11-01', direction: 'return', object_id: 4, repair_company_id: 5, carrier_id: 6 },
            }],
            [exportPath, { params: { date_from: '2026-11-10', direction: 'delivery', object_id: 3 } }],
        ])
    })

    it('identifies exports by normalized request filters', () => {
        const key = additionalServiceKeys.services_export
        const filters = { directions: ['site_work', 'delivery'], objectId: 3, itemName: 'доставка' }

        expect(key(filters)).toEqual(key({
            directions: ['delivery', 'site_work', 'site_work'],
            object_id: '3',
            item_name: '  доставка  ',
        }))
        expect(key({ direction: 'return', constructionObjectId: 4 }))
            .toEqual(key({ directions: ['return'], objectId: 4 }))
        expect(key(filters)).not.toEqual(key({ ...filters, providers: ['carrier'] }))
        expect(key(filters)).not.toEqual(key({ ...filters, objectId: 4 }))
        expect(key(filters)).not.toEqual(key({ ...filters, itemName: 'монтаж' }))
    })

    it('accepts rows and rejects pagination envelopes or other invalid responses', async () => {
        const rows = [{ id: 21 }]
        expect(unwrapList(rows)).toBe(rows)
        const envelope = { results: rows, next: null }
        expect(() => unwrapList(envelope)).toThrow()

        vi.mocked(api.get)
            .mockResolvedValueOnce({ data: envelope })
            .mockResolvedValueOnce({ data: { detail: 'Unexpected payload' } })
        await expect(fetchExportAdditionalServices()).rejects.toThrow()
        await expect(fetchExportAdditionalServices()).rejects.toThrow()
    })
})
