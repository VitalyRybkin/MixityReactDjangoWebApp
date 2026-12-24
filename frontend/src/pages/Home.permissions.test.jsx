import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import { QueryClient, QueryClientProvider, defaultScheduler, notifyManager } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api, { startAuthSession } from '../api.js'
import { orderKeys } from '../features/orders/utils/orders.queries.js'

import Home from './Home.jsx'
import { AuthContext } from './auth/context/useAuth.js'
import { PERMISSIONS } from './auth/permissions.js'

vi.mock('@mui/x-data-grid', () => ({
    DataGrid: ({ rows, loading }) => (
        <output data-grid aria-busy={loading}>
            {rows.map((row) => row.client.name)}
        </output>
    ),
}))
vi.mock('../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('./components/FilterSidebar.jsx', () => ({
    default: ({ customers, warehouses }) => <output>{[...customers, ...warehouses].map((item) => item.name)}</output>,
}))

let container
let root
let client
const list = '/api/orders/'
const resources = '/api/orders/resources/'
const responses = {
    [list]: [{ id: 42, client: { name: 'Private order' }, status: 'completed' }],
    [resources]: {
        customers: [{ id: 8, name: 'Private customer' }],
        warehouses: [{ id: 5, name: 'Private warehouse' }],
    },
}

beforeEach(() => {
    notifyManager.setScheduler(queueMicrotask)
    startAuthSession('access', 'refresh')
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    vi.spyOn(api, 'get').mockImplementation(async (path) => ({ data: responses[path] }))
})

afterEach(async () => {
    await act(async () => root.unmount())
    client.clear()
    container.remove()
    localStorage.clear()
    notifyManager.setScheduler(defaultScheduler)
    vi.restoreAllMocks()
})

async function renderAccount(id, permissions) {
    const auth = {
        user: { id },
        isAuthenticated: true,
        hasPermission: (permission) => permissions.includes(permission),
    }
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <AuthContext.Provider value={auth}>
                    <MemoryRouter>
                        <Home />
                    </MemoryRouter>
                </AuthContext.Provider>
            </QueryClientProvider>,
        ),
    )
}

function expectEmptyDashboard() {
    expect(container.querySelector('[data-grid]').getAttribute('aria-busy')).toBe('false')
    expect(container.querySelector('.MuiCard-root')).toBeNull()
    expect(container.textContent).toContain('На выбранный период доставки заказов нет.')
    expect(container.textContent).not.toContain('Private')
}

it.each([
    PERMISSIONS.repairRequests.view,
    PERMISSIONS.orders.add,
    PERMISSIONS.orders.change,
    PERMISSIONS.orders.export,
])('does not request orders or resources or wait for disabled queries with only %s', async (permission) => {
    await renderAccount(1, [permission])
    expect(api.get).not.toHaveBeenCalled()
    expectEmptyDashboard()
})

it.each([
    ['order-only', [PERMISSIONS.orders.view]],
    ['fully authorized', [...Object.values(PERMISSIONS.orders), PERMISSIONS.customers.view]],
])('loads the list and filter resources for a %s account', async (_, permissions) => {
    await renderAccount(1, permissions)
    expect(api.get.mock.calls.map(([path]) => path).sort()).toEqual([list, resources])
    expect(container.textContent).toContain('Private order')
    expect(container.textContent).toContain('Private customer')
    expect(container.textContent).toContain('Private warehouse')
})

it('loads only authorized filter resources for an exporter with form access', async () => {
    await renderAccount(1, [PERMISSIONS.orders.export, PERMISSIONS.orders.add])
    expect(api.get.mock.calls.map(([path]) => path)).toEqual([resources])
    expect(container.textContent).toContain('Private warehouse')
    expect(container.textContent).not.toContain('Private order')
})

it('hides cached data after permission loss within the same session', async () => {
    await renderAccount(1, [PERMISSIONS.orders.view])
    await renderAccount(1, [])
    expect(client.getQueryData(orderKeys.resources())).toEqual(responses[resources])
    expectEmptyDashboard()
})

it('hides cached data after account replacement even after invalidation', async () => {
    await renderAccount(1, [PERMISSIONS.orders.view])
    expect(container.textContent).toContain('Private order')
    expect(container.textContent).toContain('Private customer')
    api.get.mockClear()
    startAuthSession('replacement', 'replacement-refresh')
    await renderAccount(2, [PERMISSIONS.repairRequests.view])
    await act(async () => client.invalidateQueries({ queryKey: orderKeys.all }))
    expect(client.getQueriesData({ queryKey: orderKeys.lists() })[0][1]).toEqual(responses[list])
    expectEmptyDashboard()
    expect(api.get).not.toHaveBeenCalled()
})

it('uses the local date on each opening even if the previous period is cached', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
        localStorage.setItem('orders_filters_cache', JSON.stringify({
            dateFrom: '2026-11-02', dateTo: '2026-11-05', customerId: 8,
        }))
        for (const day of [10, 11]) {
            vi.setSystemTime(new Date(2026, 10, day, 0, 5))
            await renderAccount(1, [PERMISSIONS.orders.view])
            expect(api.get).toHaveBeenCalledWith(list, expect.objectContaining({
                params: expect.objectContaining({
                    date_from: '2026-11-02', date_to: `2026-11-${day}`, customer_id: 8,
                }),
            }))
            await act(async () => root.render(null))
            api.get.mockClear()
        }
    } finally {
        vi.useRealTimers()
    }
})
