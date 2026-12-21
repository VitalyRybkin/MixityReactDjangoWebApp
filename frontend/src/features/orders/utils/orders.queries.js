import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api, { getAuthSessionGeneration } from '../../../api.js'
import { isDocumentAttachment, readDocumentResponse } from '../../../utils/documentResponse.js'
import { LIST_STALE_TIME, REFERENCE_STALE_TIME } from '../../../utils/query.constants.js'

import { orderApiPaths } from './orderApiPaths.js'
import { qualityPassportKeys } from './qualityPassports.queries.js'

// --- UTILS ---
const unwrapList = (data) => {
    if (Array.isArray(data)) return data
    if (Array.isArray(data?.results)) return data.results
    return []
}

const handlePassportSaveError = (queryClient, error, onPassportConflict) => {
    if (error?.response?.status !== 409) return

    onPassportConflict?.(error)
    return queryClient.invalidateQueries({ queryKey: qualityPassportKeys.all })
}

// --- QUERY KEYS ---
export const orderKeys = {
    all: ['orders'],

    lists: () => [...orderKeys.all, 'list'],

    list: (filters = {}) => [
        ...orderKeys.lists(),
        {
            dateFrom: filters.dateFrom || '',
            dateTo: filters.dateTo || '',
            status: filters.status || '',
            customerId: filters.customerId || '',
            warehouseId: filters.warehouseId || '',
            productId: filters.productId || '',
            samples: filters.samples ?? '',
            noUpd: filters.no_upd ?? '',
        },
    ],

    detail: (id) => [...orderKeys.all, 'detail', String(id)],

    resources: () => [...orderKeys.all, 'resources', getAuthSessionGeneration()],

    download: (filters = {}) => [
        ...orderKeys.all,
        'download',
        {
            dateFrom: filters.dateFrom || '',
            dateTo: filters.dateTo || '',
            status: filters.status || '',
            customerId: filters.customerId || '',
            warehouseId: filters.warehouseId || '',
            productId: filters.productId || '',
            samples: filters.samples === true,
            noUpd: filters.no_upd === true,
        },
    ],
}

// --- API FUNCTIONS ---

export const fetchOrderResources = async () => {
    const res = await api.get(orderApiPaths.resources())
    return res.data
}

export async function fetchOrders(filters = {}, signal) {
    const params = {}

    if (filters.dateFrom) {
        params.date_from = filters.dateFrom
    }

    if (filters.dateTo) {
        params.date_to = filters.dateTo
    }

    if (filters.status) {
        params.status = filters.status
    }

    if (filters.customerId) {
        params.customer_id = filters.customerId
    }

    if (filters.warehouseId) {
        params.warehouse_id = filters.warehouseId
    }

    if (filters.productId) {
        params.product_id = filters.productId
    }

    if (filters.samples === true) {
        params.samples = true
    }

    if (filters.no_upd === true) {
        params.no_upd = true
    }

    const res = await api.get(orderApiPaths.listCreate(), {
        params,
        signal,
    })

    return res.data
}

export const fetchExportOrders = async ({
    dateFrom,
    dateTo,
    status,
    customerId,
    warehouseId,
    productId,
    samples,
    no_upd,
} = {}) => {
    const params = {}

    if (dateFrom) params.date_from = dateFrom
    if (dateTo) params.date_to = dateTo
    if (status) params.status = status
    if (customerId) params.customer_id = customerId
    if (warehouseId) params.warehouse_id = warehouseId
    if (productId) params.product_id = productId
    if (samples === true) params.samples = true
    if (no_upd === true) params.no_upd = true

    const res = await api.get(orderApiPaths.download(), { params })
    return unwrapList(res.data)
}

export const fetchOrderDetail = async (id) => {
    const res = await api.get(orderApiPaths.detail(id))
    return res.data
}

export const createOrder = async (payload) => {
    const res = await api.post(orderApiPaths.listCreate(), payload)
    return res.data
}

export const updateOrder = async ({ id, payload }) => {
    const res = await api.patch(orderApiPaths.detail(id), payload)
    return res.data
}

export const deleteOrder = async (id) => {
    await api.delete(orderApiPaths.detail(id))
    return id
}

export const uploadUpd = async ({ id, file }) => {
    if (file === null) {
        const res = await api.patch(orderApiPaths.uploadUpd(id), {
            upd_pdf: null,
        })

        return res.data
    }

    const formData = new FormData()
    formData.append('upd_pdf', file)

    const res = await api.patch(orderApiPaths.uploadUpd(id), formData)

    return res.data
}

export const viewUpd = async (id) => {
    const document = await readDocumentResponse(
        api.get(orderApiPaths.viewUpd(id), {
            responseType: 'blob',
        }),
    )
    if (document.mediaType !== 'application/pdf' && !isDocumentAttachment(document.disposition)) {
        throw new Error('Сервер не вернул файл УПД.')
    }
    return document
}

// --- HOOKS ---

export function useGetOrderResources(options = {}) {
    return useQuery({
        queryKey: orderKeys.resources(),
        queryFn: fetchOrderResources,
        staleTime: REFERENCE_STALE_TIME,
        ...options,
    })
}

export function useGetOrders(filters = {}, { enabled = true } = {}) {
    return useQuery({
        queryKey: orderKeys.list(filters),
        queryFn: ({ signal }) => fetchOrders(filters, signal),
        staleTime: LIST_STALE_TIME,
        enabled,
    })
}

export function useExportOrders(filters = {}) {
    return useQuery({
        queryKey: orderKeys.download(filters),
        queryFn: () =>
            fetchExportOrders({
                dateFrom: filters.dateFrom || '',
                dateTo: filters.dateTo || '',
                status: filters.status || '',
                customerId: filters.customerId || '',
                warehouseId: filters.warehouseId || '',
                productId: filters.productId || '',
                samples: filters.samples === true,
                no_upd: filters.no_upd === true,
            }),
        enabled: false,
    })
}

export function useGetOrder(id, options = {}) {
    return useQuery({
        queryKey: orderKeys.detail(id),
        queryFn: () => fetchOrderDetail(id),
        ...options,
        enabled: Boolean(id) && options.enabled !== false,
    })
}

export function useCreateOrder({ onPassportConflict } = {}) {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: createOrder,
        onError: (error) => handlePassportSaveError(queryClient, error, onPassportConflict),
        onSuccess: async () => {
            await queryClient.invalidateQueries({ queryKey: orderKeys.all })
            await queryClient.invalidateQueries({ queryKey: qualityPassportKeys.all })
        },
    })
}

export function useUpdateOrder({ onPassportConflict } = {}) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: updateOrder,
        onError: (error) => handlePassportSaveError(queryClient, error, onPassportConflict),

        onSuccess: async (_, variables) => {
            await queryClient.invalidateQueries({
                queryKey: orderKeys.lists(),
            })

            await queryClient.invalidateQueries({
                queryKey: orderKeys.detail(variables.id),
            })

            await queryClient.invalidateQueries({ queryKey: qualityPassportKeys.all })
        },
    })
}

export function useDeleteOrder() {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: deleteOrder,

        onSuccess: async (_, id) => {
            await queryClient.invalidateQueries({
                queryKey: orderKeys.lists(),
            })

            queryClient.removeQueries({
                queryKey: orderKeys.detail(id),
            })
        },
    })
}

export function useUploadUpd({ onSuccess } = {}) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: uploadUpd,

        onSuccess: async (data, variables) => {
            await queryClient.invalidateQueries({
                queryKey: orderKeys.detail(variables.id),
            })

            await queryClient.invalidateQueries({
                queryKey: orderKeys.lists(),
            })

            onSuccess?.(data, variables)
        },
    })
}
