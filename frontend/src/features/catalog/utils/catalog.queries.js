import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '../../../api.js'
import { LIST_STALE_TIME, REFERENCE_STALE_TIME } from '../../../utils/query.constants.js'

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
    objectPrices: (productId, objectId) => [...productKeys.salesPricesAll(productId), { construction_object: objectId }],
    salesPrices: (productId, objectId, page) => [...productKeys.objectPrices(productId, objectId), page],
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

export const getSalesPrices = async ({ productId, objectId, page, signal }) => {
    const res = await api.get(catalogApiPaths.salesPrices(productId), {
        signal,
        params: {
            construction_object: objectId,
            page,
        },
    })

    return res.data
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

export function useGetSalesPrices(productId, objectId, page = 1) {
    return useQuery({
        queryKey: productKeys.salesPrices(productId, objectId, page),
        queryFn: ({ signal }) => getSalesPrices({ productId, objectId, page, signal }),
        enabled: Boolean(productId && objectId),
    })
}

// The lightweight latest-price endpoint requires Order access. Catalog history does not.
export function useHasSalesPrice(productId, objectId, enabled) {
    return useQuery({
        queryKey: [...productKeys.objectPrices(productId, objectId), 'available'],
        queryFn: async ({ signal }) => {
            const { data } = await api.get(catalogApiPaths.objectPrices(objectId), {
                params: { products: productId },
                signal,
            })
            return data.length > 0
        },
        enabled,
        staleTime: LIST_STALE_TIME,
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

export function useDeleteSalesPrice(productId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: ({ id }) => deleteSalesPrice(id),

        onSuccess: (_, { objectId }) =>
            queryClient.invalidateQueries({
                queryKey: productKeys.objectPrices(productId, objectId),
            }),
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

export function useCreateSalesPrice(productId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: (payload) =>
            createSalesPrice({
                productId,
                payload,
            }),

        onSuccess: (_, payload) =>
            queryClient.invalidateQueries({
                queryKey: productKeys.objectPrices(productId, payload.construction_object),
            }),
    })
}

export function useUpdateSalesPrice(productId) {
    const queryClient = useQueryClient()

    return useMutation({
        mutationFn: updateSalesPrice,

        onSuccess: (price) =>
            queryClient.invalidateQueries({
                queryKey: productKeys.objectPrices(productId, price.construction_object.id),
            }),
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
