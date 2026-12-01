import api from '../../../api.js'
import { makeParams } from './additionalServices.logic.js'

export const additionalServicePaths = {
    list: '/api/additional_services/',
    detail: (id) => `/api/additional_services/${id}/`,
    providers: '/api/additional_services/providers/',
    export: '/api/additional_services/export/',
}

export const unwrapList = (data) => {
    if (Array.isArray(data)) return data
    if (Array.isArray(data?.results) && !data.next) return data.results
    throw new Error('Invalid additional services export response')
}

export const getAdditionalServices = async (filters, page) => {
    const { data } = await api.get(additionalServicePaths.list, { params: makeParams(filters, page) })
    return data
}

export const getAdditionalService = async (id) => {
    const { data } = await api.get(additionalServicePaths.detail(id))
    return data
}

export const createAdditionalService = async (payload) => {
    const { data } = await api.post(additionalServicePaths.list, payload)
    return data
}

export const updateAdditionalService = async ({ id, payload }) => {
    const { data } = await api.patch(additionalServicePaths.detail(id), payload)
    return data
}

export const deleteAdditionalService = async (id) => {
    await api.delete(additionalServicePaths.detail(id))
    return id
}

export const getAdditionalServiceProviders = async (providerType) => {
    const { data } = await api.get(additionalServicePaths.providers, {
        params: { type: providerType },
    })
    return data
}

export const makeExportParams = ({
    dateFrom,
    dateTo,
    status,
    direction,
    directions,
    customerId,
    objectId,
    constructionObjectId,
    repairCompanyId,
    carrierId,
} = {}) => {
    const params = {
        date_from: dateFrom,
        date_to: dateTo,
        status,
        customer_id: customerId,
        object_id: objectId ?? constructionObjectId,
        repair_company_id: repairCompanyId,
        carrier_id: carrierId,
        direction: Array.isArray(directions) && directions.length
            ? [...new Set(directions)].sort()
            : direction,
    }

    return Object.fromEntries(Object.entries(params).filter(([, value]) => value))
}

export const fetchExportAdditionalServices = async (filters) => {
    const { direction, ...params } = makeExportParams(filters)
    const getRows = async (selectedDirection) => {
        const { data } = await api.get(additionalServicePaths.export, {
            params: selectedDirection ? { ...params, direction: selectedDirection } : params,
        })
        return unwrapList(data)
    }

    if (!Array.isArray(direction)) return getRows(direction)
    if (direction.length === 1) return getRows(direction[0])

    // The export endpoint accepts one direction per request.
    const groups = await Promise.all(direction.map(getRows))
    return groups.flat().sort((first, second) => second.id - first.id)
}
