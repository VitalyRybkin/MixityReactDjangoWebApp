import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { QueryClient, QueryClientProvider, defaultScheduler, notifyManager } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api, { startAuthSession } from '../../../api.js'
import { useCreateCustomer, useDeleteCustomer, useUpdateCustomer } from '../../customers/utils/customers.queries.js'

import { fetchExportOrders, fetchOrders, orderKeys, useGetOrderResources } from './orders.queries.js'

let container
let root
let client

function ResourcesProbe() {
    const { data } = useGetOrderResources()
    return <output>{data?.customers?.map(({ name }) => name).join(', ')}</output>
}

beforeEach(() => {
    notifyManager.setScheduler(queueMicrotask)
    startAuthSession('previous-access', 'previous-refresh')
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    vi.spyOn(api, 'get').mockImplementation(async () => ({
        data: { customers: [{ id: 1, name: 'Первый аккаунт' }] },
    }))
})

afterEach(async () => {
    await act(async () => root.unmount())
    client.clear()
    container.remove()
    localStorage.clear()
    notifyManager.setScheduler(defaultScheduler)
    vi.restoreAllMocks()
})

const renderProbe = async () => {
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <ResourcesProbe />
            </QueryClientProvider>,
        ),
    )
}

it('does not reuse cached customer resources after the authenticated session changes', async () => {
    await renderProbe()
    expect(container.querySelector('output').textContent).toBe('Первый аккаунт')
    expect(api.get.mock.calls[0][0]).toBe('/api/orders/resources/')
    const previousSessionKey = orderKeys.resources()

    api.get.mockResolvedValueOnce({
        data: { customers: [{ id: 2, name: 'Второй аккаунт' }] },
    })
    startAuthSession('next-access', 'next-refresh')
    await renderProbe()

    expect(orderKeys.resources()).not.toEqual(previousSessionKey)
    expect(container.querySelector('output').textContent).toBe('Второй аккаунт')
    expect(api.get).toHaveBeenCalledTimes(2)
})

it.each(['resolved', 'rejected'])(
    'ignores a delayed %s resource request after account replacement',
    async (outcome) => {
        const pending = Promise.withResolvers()
        api.get.mockReturnValueOnce(pending.promise)
        await renderProbe()
        const oldKey = orderKeys.resources()
        expect(client.getQueryState(oldKey).fetchStatus).toBe('fetching')
        startAuthSession('new-access', 'new-refresh')
        const next = { customers: [{ id: 2, name: 'Текущий аккаунт' }] }
        api.get.mockResolvedValueOnce({ data: next })
        await renderProbe()
        expect(container.textContent).toBe('Текущий аккаунт')
        await act(async () => {
            if (outcome === 'resolved') pending.resolve({ data: { customers: [{ id: 1, name: 'Чужие данные' }] } })
            else pending.reject(new Error('stale request'))
        })
        expect(container.textContent).toBe('Текущий аккаунт')
        expect(client.getQueryState(oldKey).fetchStatus).toBe('idle')
        expect(client.getQueryData(orderKeys.resources())).toEqual(next)
        expect(api.get).toHaveBeenCalledTimes(2)
    },
)

it('does not fall back to a cached customer list when the next session is denied', async () => {
    await renderProbe()
    expect(container.textContent).toBe('Первый аккаунт')
    startAuthSession('new-access', 'new-refresh')
    api.get.mockRejectedValueOnce({ response: { status: 403 } })
    await renderProbe()
    expect(client.getQueryState(orderKeys.resources()).status).toBe('error')
    expect(container.textContent).toBe('')
})

it('uses the selected customer ID in the order list request', async () => {
    await fetchOrders({ customerId: 14 })
    expect(api.get).toHaveBeenCalledWith('/api/orders/', expect.objectContaining({ params: { customer_id: 14 } }))
})

it.each([
    [fetchOrders, orderKeys.list, '/api/orders/'],
    [fetchExportOrders, orderKeys.download, '/api/orders/export/'],
])('includes the construction object in requests and cache keys for %s', async (fetch, key, url) => {
    const filters = { customerId: 14, constructionObjectId: 15 }
    await fetch(filters)
    expect(api.get).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
            params: { customer_id: 14, construction_object_id: 15 },
        }),
    )
    expect(key(filters)).not.toEqual(key({ ...filters, constructionObjectId: 16 }))
})

it.each([
    ['post', useCreateCustomer, { name: 'Новый' }],
    ['patch', useUpdateCustomer, { id: 1, payload: { name: 'Обновлённый' } }],
    ['delete', useDeleteCustomer, 1],
])('invalidates cached filter choices after customer %s', async (method, useMutationHook, payload) => {
    let mutate
    function Editor() {
        mutate = useMutationHook().mutateAsync
        return null
    }
    vi.spyOn(api, method).mockResolvedValue({ data: { id: 1 } })
    const key = orderKeys.resources()
    client.setQueryData(key, { customers: [{ id: 1, name: 'Первый аккаунт' }] })
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <Editor />
            </QueryClientProvider>,
        ),
    )
    await act(async () => {
        await mutate(payload)
    })
    expect(client.getQueryState(key).isInvalidated).toBe(true)
})
