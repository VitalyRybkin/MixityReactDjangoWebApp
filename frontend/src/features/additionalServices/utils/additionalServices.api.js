import api from '../../../api.js'

import { makeFilterParams, makeParams } from './additionalServices.logic.js'

export const additionalServicePaths = {
    list: '/api/additional_services/',
    detail: (id) => `/api/additional_services/${id}/`,
    carriers: '/api/additional_services/carriers/',
    export: '/api/additional_services/export/',
}

export const unwrapList = (data) => {
    if (Array.isArray(data)) return data
    throw new Error('Invalid additional services export response: expected an unpaginated array')
}

export const getAdditionalServices = async (filters, page, signal, pageSize = 10) => {
    const { data } = await api.get(additionalServicePaths.list, { params: makeParams(filters, page, pageSize), signal })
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

export const updateAdditionalService = async ({ id, payload, method = 'patch' }) => {
    const url = additionalServicePaths.detail(id)
    const { data } = method === 'put' ? await api.put(url, payload) : await api.patch(url, payload)
    return data
}

export const deleteAdditionalService = async (id) => {
    await api.delete(additionalServicePaths.detail(id))
    return id
}

export const getAdditionalServiceCarriers = async () => {
    const { data } = await api.get(additionalServicePaths.carriers)
    return data
}

export const fetchExportAdditionalServices = async (filters) => {
    const { data } = await api.get(additionalServicePaths.export, {
        params: makeFilterParams(filters),
    })
    return unwrapList(data)
}
