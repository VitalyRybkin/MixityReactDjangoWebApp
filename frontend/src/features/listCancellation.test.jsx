import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'

import api from '../api.js'

import { useAdditionalServices } from './additionalServices/utils/additionalServices.queries.js'
import { useGetOrders } from './orders/utils/orders.queries.js'
import { useGetRepairRequests } from './repairs/utils/repair.queries.js'

vi.mock('../api.js', () => ({ default: { get: vi.fn(() => new Promise(() => {})) } }))

function Lists() {
    useGetOrders()
    useGetRepairRequests({})
    useAdditionalServices({}, 1)
    return null
}

it('aborts pending list HTTP requests when their last observers unmount', async () => {
    const client = new QueryClient()
    const root = createRoot(document.createElement('div'))
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <Lists />
            </QueryClientProvider>,
        ),
    )
    const signals = api.get.mock.calls.map(([, options]) => options.signal)
    expect(signals).toHaveLength(3)
    for (const signal of signals) expect(signal.aborted).toBe(false)

    await act(async () => root.unmount())
    for (const signal of signals) expect(signal.aborted).toBe(true)
    client.clear()
})
