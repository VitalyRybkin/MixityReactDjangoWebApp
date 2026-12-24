import { useCallback } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
    createAdditionalService,
    deleteAdditionalService,
    fetchExportAdditionalServices,
    getAdditionalService,
    getAdditionalServiceCarriers,
    getAdditionalServices,
    updateAdditionalService,
} from './additionalServices.api.js'
import { makeFilterParams } from './additionalServices.logic.js'

const all = ['additionalServices']
const filterKey = (filters) =>
    Object.fromEntries(Object.entries(makeFilterParams(filters)).map(([key, value]) => [key, String(value)]))

export const additionalServiceKeys = {
    all,
    lists: () => [...all, 'list'],
    list: (filters, page, pageSize = 10) => [...additionalServiceKeys.lists(), filterKey(filters), page, pageSize],
    detail: (id) => [...all, 'detail', String(id)],
    carriers: () => [...all, 'carriers'],
    services_export: (filters) => [...all, 'services_export', filterKey(filters)],
}

export const useAdditionalServices = (filters, page, pageSize = 10) =>
    useQuery({
        queryKey: additionalServiceKeys.list(filters, page, pageSize),
        queryFn: ({ signal }) => getAdditionalServices(filters, page, signal, pageSize),
    })

export const useAdditionalService = (id) =>
    useQuery({
        queryKey: additionalServiceKeys.detail(id),
        queryFn: () => getAdditionalService(id),
        enabled: Boolean(id),
    })

export const useAdditionalServiceProviders = () =>
    useQuery({
        queryKey: additionalServiceKeys.carriers(),
        queryFn: getAdditionalServiceCarriers,
        staleTime: 5 * 60 * 1000,
    })

const useWriteMutation = (mutationFn) => {
    const client = useQueryClient()
    return useMutation({
        mutationFn,
        onSuccess: () => client.invalidateQueries({ queryKey: all }),
    })
}

export const useCreateAdditionalService = () => useWriteMutation(createAdditionalService)
export const useUpdateAdditionalService = () => useWriteMutation(updateAdditionalService)
export const useDeleteAdditionalService = () => useWriteMutation(deleteAdditionalService)

export function useExportAdditionalServices({ filters: defaultFilters } = {}) {
    const queryClient = useQueryClient()

    return useCallback(
        (filters = defaultFilters) =>
            queryClient.fetchQuery({
                queryKey: additionalServiceKeys.services_export(filters),
                queryFn: () => fetchExportAdditionalServices(filters),
                staleTime: 0,
            }),
        [queryClient, defaultFilters],
    )
}
