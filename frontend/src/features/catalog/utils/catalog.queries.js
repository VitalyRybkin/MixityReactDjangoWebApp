import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '../../../api.js'
import { REFERENCE_STALE_TIME } from '../../../utils/query.constants.js'
import { customerKeys } from '../../customers/utils/customers.queries.js'

import { catalogApiPaths } from './catalogApiPaths.js'

const unwrapList = (data) => {
    if (Array.isArray(data)) return data
    if (Array.isArray(data?.results)) return data.results
    return []
}

export const productKeys = {
    all: ['products'],
    list: () => [...productKeys.all, 'list'],
    detail: (id) => [...productKeys.all, 'detail', String(id)],
    salesPricesAll: (productId) => ['sales-prices', productId],
    customerPrices: (productId, customerId) => [...productKeys.salesPricesAll(productId), { customer: customerId }],
    salesPrices: (productId, customerId, page) => [...productKeys.customerPrices(productId, customerId), page],
    purchasePricesAll: (productId) => ['purchase-prices', productId],
    purchasePrices: (productId, warehouseId, page) => [...productKeys.purchasePricesAll(productId), warehouseId, page],
}

// --- API FUNCTIONS ---

export const fetchProducts = async () => {
    const res = await api.get(catalogApiPaths.listCreate())

    return unwrapList(res.data)
}

export const fetchProduct = async (id) => {
    const res = await api.get(catalogApiPaths.detail(id))

    return res.data
}

export const getSalesPrices = async ({ productId, customerId, page, signal }) => {
    const res = await api.get(catalogApiPaths.salesPrices(productId), {
        signal,
        params: {
            customer: customerId,
            page,
        },
    })

    const { data } = res
    if (!Array.isArray(data?.results) || !Number.isInteger(data.count) ||
        data.results.some((row) => String(row.customer?.id ?? row.customer) !== String(customerId))) {
        throw new Error('Некорректная история цен покупателя')
    }
    return data
}

export const getPurchasePrices = async ({ productId, warehouseId, page }) => {
    const res = await api.get(catalogApiPaths.purchasePrices(productId), {
        params: {
            warehouse: warehouseId,
            page,
        },
    })

    return res.data
}

export const createSalesPrice = async ({ productId, payload }) => {
    const res = await api.post(catalogApiPaths.salesPrices(productId), payload)

    return res.data
}

export const updateSalesPrice = async ({ id, payload }) => {
    const res = await api.patch(catalogApiPaths.salesPriceDetail(id), payload)
    return res.data
}

export const createPurchasePrice = async ({ productId, payload }) => {
    const res = await api.post(catalogApiPaths.purchasePrices(productId), payload)

    return res.data
}

export const updatePurchasePrice = async ({ id, payload }) => {
    const res = await api.patch(catalogApiPaths.purchasePriceDetail(id), payload)
    return res.data
}

export const deleteSalesPrice = async (id) => {
    await api.delete(catalogApiPaths.salesPriceDetail(id))
}

export const deletePurchasePrice = async (id) => {
    await api.delete(catalogApiPaths.purchasePriceDetail(id))
}

// --- QUERIES ---

export function useGetProducts() {
    return useQuery({
        queryKey: productKeys.list(),
        queryFn: fetchProducts,
        staleTime: REFERENCE_STALE_TIME,
    })
}

export function useGetProduct(id) {
    return useQuery({
        queryKey: productKeys.detail(id),
        queryFn: () => fetchProduct(id),
        enabled: Boolean(id),
    })
}

export function useGetSalesPrices(productId, customerId, page = 1) {
    return useQuery({
        queryKey: productKeys.salesPrices(productId, customerId, page),
        queryFn: ({ signal }) => getSalesPrices({ productId, customerId, page, signal }),
        enabled: Boolean(productId && customerId),
        placeholderData: undefined,
    })
}

export function useGetPurchasePrices(productId, warehouseId, page = 1) {
    return useQuery({
        queryKey: productKeys.purchasePrices(productId, warehouseId, page),

        queryFn: () =>
            getPurchasePrices({
                productId,
                warehouseId,
                page,
            }),

        enabled: Boolean(productId && warehouseId),
    })
}

function invalidateSalesPrices(queryClient, productId, customerId, objectId) {
    const [resource, id] = customerKeys.objectPrices(objectId)
    return Promise.all([
        queryClient.invalidateQueries({ queryKey: productKeys.customerPrices(productId, customerId) }),
        queryClient.invalidateQueries({
            queryKey: [resource, id],
            predicate: ({ queryKey }) => queryKey[2].includes(Number(productId)),
        }),
    ])
}

export function useDeleteSalesPrice(productId, customerId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: ({ id }) => deleteSalesPrice(id),

        onSuccess: (_, { objectId }) => invalidateSalesPrices(queryClient, productId, customerId, objectId),
    })
}

export function useDeletePurchasePrice(productId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: deletePurchasePrice,

        onSuccess: () =>
            queryClient.invalidateQueries({
                queryKey: productKeys.purchasePricesAll(productId),
            }),
    })
}

// --- MUTATIONS ---

export function useCreateSalesPrice(productId, customerId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: (payload) =>
            createSalesPrice({
                productId,
                payload,
            }),

        onSuccess: (_, payload) => invalidateSalesPrices(queryClient, productId, customerId, payload.construction_object),
    })
}

export function useUpdateSalesPrice(productId, customerId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: updateSalesPrice,

        onSuccess: (price) => invalidateSalesPrices(queryClient, productId, customerId, price.construction_object.id),
    })
}

export function useCreatePurchasePrice(productId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: (payload) =>
            createPurchasePrice({
                productId,
                payload,
            }),

        onSuccess: () =>
            queryClient.invalidateQueries({
                queryKey: productKeys.purchasePricesAll(productId),
            }),
    })
}

export function useUpdatePurchasePrice(productId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: updatePurchasePrice,

        onSuccess: () =>
            queryClient.invalidateQueries({
                queryKey: productKeys.purchasePricesAll(productId),
            }),
    })
}
