import { useMemo } from 'react'

import { useGetCustomerObjects } from '../../customers/utils/customers.queries.js'

export const byName = (a, b) => a.name.localeCompare(b.name, 'ru', { sensitivity: 'base' })

export function usePriceObjects(customerId) {
    const { data, isLoading, isError } = useGetCustomerObjects(customerId)
    const objects = useMemo(() => [...(data ?? [])].sort(byName), [data])
    return { objects, isLoading, isError }
}
