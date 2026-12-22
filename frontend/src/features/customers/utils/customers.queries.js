import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '../../../api.js'
import { REFERENCE_STALE_TIME } from '../../../utils/query.constants.js'
import { orderKeys } from '../../orders/utils/orders.queries.js'

import { constructionObjectsApiPaths, customerApiPaths, rentalContractsApiPaths } from './customerApiPaths.js'

// --- UTILS ---
const unwrapList = (data) => {
    if (Array.isArray(data)) return data
    if (Array.isArray(data?.results)) return data.results
    return []
}

// --- QUERY KEYS ---
export const customerKeys = {
    all: ['customer'],
    list: () => [...customerKeys.all, 'list'],
    detail: (id) => [...customerKeys.all, 'detail', String(id)],
    objectDetail: (id, objectId) => [...customerKeys.detail(id), 'object', String(objectId)],
    objects: (id) => [...customerKeys.detail(id), 'objects'],
    contracts: (id) => [...customerKeys.detail(id), 'contracts'],
    objectPrices: (objectId, productIds = []) => [
        'construction-object-prices',
        Number(objectId),
        [...new Set(productIds.map(Number))].filter((id) => Number.isSafeInteger(id) && id > 0).sort((a, b) => a - b),
    ],
}

// --- API FUNCTIONS ---
export const fetchCustomers = async () => {
    const res = await api.get(customerApiPaths.listCreate())
    return unwrapList(res.data)
}

export const fetchCustomerDetail = async (id) => {
    const res = await api.get(customerApiPaths.detail(id))
    return res.data
}

export const fetchCustomerObjectDetail = async (id, objectId) => {
    const res = await api.get(constructionObjectsApiPaths.detail(id, objectId))
    return res.data
}

export const fetchCustomerObjects = async (id) => {
    const res = await api.get(constructionObjectsApiPaths.listCreate(id))
    return unwrapList(res.data)
}

export const fetchConstructionObjectPrices = async (objectId, productIds, signal) => {
    const { data } = await api.get(constructionObjectsApiPaths.prices(objectId), {
        signal,
        params: {
            products: productIds,
        },
        paramsSerializer: {
            indexes: null,
        },
    })
    if (!Array.isArray(data)) throw new Error('Некорректный ответ при загрузке цен объекта')
    return data
}

export const createCustomer = async (payload) => {
    const res = await api.post(customerApiPaths.listCreate(), payload)
    return res.data
}

export const updateCustomer = async ({ id, payload }) => {
    const res = await api.patch(customerApiPaths.detail(id), payload)
    return res.data
}

export const deleteCustomer = async (id) => {
    await api.delete(customerApiPaths.detail(id))
    return id
}

export const deleteCustomerObject = async ({ id, objectId }) => {
    if (objectId == null) {
        throw new Error('Construction object ID is missing')
    }

    await api.delete(constructionObjectsApiPaths.detail(id, objectId))
    return objectId
}

export const createConstructionObject = async ({ id, payload }) => {
    const res = await api.post(constructionObjectsApiPaths.listCreate(id), payload)
    return res.data
}

export const updateConstructionObject = async ({ id, objectId, payload }) => {
    const res = await api.patch(constructionObjectsApiPaths.detail(id, objectId), payload)
    return res.data
}

// --- HOOKS ---

export function useGetCustomers({ enabled = true } = {}) {
    return useQuery({
        queryKey: customerKeys.list(),
        queryFn: fetchCustomers,
        enabled,
        staleTime: REFERENCE_STALE_TIME,
    })
}

export function useGetCustomer(id) {
    return useQuery({
        queryKey: customerKeys.detail(id),
        queryFn: () => fetchCustomerDetail(id),
        enabled: Boolean(id),
    })
}

export function useGetCustomerObject(id, objectId) {
    return useQuery({
        queryKey: customerKeys.objectDetail(id, objectId),
        queryFn: () => fetchCustomerObjectDetail(id, objectId),
        enabled: Boolean(id && objectId),
    })
}

export function useGetCustomerObjects(id) {
    return useQuery({
        queryKey: customerKeys.objects(id),
        queryFn: () => fetchCustomerObjects(id),
        enabled: Boolean(id),
        staleTime: REFERENCE_STALE_TIME,
    })
}

export function useGetConstructionObjectPrices(objectId, productIds = []) {
    const queryKey = customerKeys.objectPrices(objectId, productIds)
    const [, id, products] = queryKey
    return useQuery({
        queryKey,
        queryFn: ({ signal }) => fetchConstructionObjectPrices(id, products, signal),
        // A global keepPreviousData default must never bridge two objects.
        placeholderData: undefined,
        enabled: Number.isSafeInteger(id) && id > 0 && products.length > 0,
    })
}

export function useCreateCustomerObject() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: createConstructionObject,
        onSuccess: async () => {
            await queryClient.invalidateQueries({ queryKey: customerKeys.all })
        },
    })
}

export function useUpdateCustomerObject() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: updateConstructionObject,
        onSuccess: (_, { id, objectId }) => {
            return Promise.all([
                queryClient.invalidateQueries({
                    queryKey: customerKeys.objects(id),
                }),
                queryClient.invalidateQueries({
                    queryKey: customerKeys.objectDetail(id, objectId),
                }),
            ])
        },
    })
}

export function useCreateCustomer() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: createCustomer,
        onSuccess: async () => {
            await Promise.all([
                queryClient.invalidateQueries({ queryKey: customerKeys.all }),
                queryClient.invalidateQueries({ queryKey: orderKeys.resources() }),
            ])
        },
    })
}

export function useUpdateCustomer() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: updateCustomer,
        onSuccess: (_, { id }) =>
            Promise.all([
                queryClient.invalidateQueries({ queryKey: customerKeys.list() }),
                queryClient.invalidateQueries({ queryKey: orderKeys.resources() }),
                queryClient.invalidateQueries({ queryKey: customerKeys.detail(id) }),
                queryClient.invalidateQueries({ queryKey: ['object-detail', customerApiPaths.detail(id)] }),
            ]),
    })
}

export function useDeleteCustomer() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: deleteCustomer,
        onSuccess: async (id) => {
            await Promise.all([
                queryClient.invalidateQueries({ queryKey: customerKeys.list() }),
                queryClient.invalidateQueries({ queryKey: orderKeys.resources() }),
            ])
            queryClient.removeQueries({ queryKey: customerKeys.detail(id) })
        },
    })
}

export function useDeleteCustomerObject() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: deleteCustomerObject,
        onSuccess: async (_, { id, objectId }) => {
            queryClient.removeQueries({
                queryKey: customerKeys.objectDetail(id, objectId),
            })
            await queryClient.invalidateQueries({
                queryKey: customerKeys.objects(id),
            })
        },
    })
}

// --- RENTAL CONTRACT API ---
export const fetchCustomerContracts = async (customerId) => {
    const res = await api.get(rentalContractsApiPaths.listCreate(customerId))
    return unwrapList(res.data)
}

export const createCustomerContract = async ({ customerId, payload }) => {
    const res = await api.post(rentalContractsApiPaths.listCreate(customerId), payload)
    return res.data
}

export const updateCustomerContract = async ({ customerId, contractId, payload }) => {
    const res = await api.patch(rentalContractsApiPaths.detail(customerId, contractId), payload)
    return res.data
}

export const deleteCustomerContract = async ({ customerId, contractId }) => {
    await api.delete(rentalContractsApiPaths.detail(customerId, contractId))
    return contractId
}

export function useGetCustomerContracts(customerId) {
    return useQuery({
        queryKey: customerKeys.contracts(customerId),
        queryFn: () => fetchCustomerContracts(customerId),
        enabled: Boolean(customerId),
    })
}

async function invalidateCustomerContractData(queryClient, customerId) {
    await Promise.all([
        queryClient.invalidateQueries({ queryKey: customerKeys.contracts(customerId) }),
        queryClient.invalidateQueries({ queryKey: customerKeys.detail(customerId), exact: true }),
        queryClient.invalidateQueries({ queryKey: customerKeys.list() }),
        queryClient.invalidateQueries({ queryKey: ['object-detail', customerApiPaths.detail(customerId)] }),
    ])
}

export function useCreateCustomerContract() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: createCustomerContract,
        onSuccess: (_, { customerId }) => invalidateCustomerContractData(queryClient, customerId),
    })
}

export function useUpdateCustomerContract() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: updateCustomerContract,
        onSuccess: (_, { customerId }) => invalidateCustomerContractData(queryClient, customerId),
    })
}

export function useDeleteCustomerContract() {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: deleteCustomerContract,
        onSuccess: (_, { customerId }) => invalidateCustomerContractData(queryClient, customerId),
    })
}
