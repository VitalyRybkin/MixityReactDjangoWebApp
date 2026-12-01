import { useCallback } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
    createAdditionalService,
    deleteAdditionalService,
    fetchExportAdditionalServices,
    getAdditionalService,
    getAdditionalServiceProviders,
    getAdditionalServices,
    updateAdditionalService,
} from './additionalServices.api.js'
import { makeFilterParams } from './additionalServices.logic.js'

const all = ['additionalServices']
export const additionalServiceKeys = {
    all,
    list: (filters, page) => [...all, 'list', filters, page],
    detail: (id) => [...all, 'detail', String(id)],
    providers: (providerType) => [...all, 'providers', providerType],
    services_export: (filters) => {
        const params = makeFilterParams(filters)
        const keyParams = Object.fromEntries(Object.entries(params).map(([key, value]) => [key, String(value)]))
        return [...all, 'services_export', keyParams]
    },
}

export const useAdditionalServices = (filters, page) =>
    useQuery({
        queryKey: additionalServiceKeys.list(filters, page),
        queryFn: () => getAdditionalServices(filters, page),
    })

export const useAdditionalService = (id) =>
    useQuery({
        queryKey: additionalServiceKeys.detail(id),
        queryFn: () => getAdditionalService(id),
        enabled: Boolean(id),
    })

export const useAdditionalServiceProviders = (providerType) =>
    useQuery({
        queryKey: additionalServiceKeys.providers(providerType),
        queryFn: () => getAdditionalServiceProviders(providerType),
        staleTime: 5 * 60 * 1000,
        enabled: Boolean(providerType),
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
