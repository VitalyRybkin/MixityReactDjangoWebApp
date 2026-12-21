import { StrictMode, act, useState } from 'react'
import { createRoot } from 'react-dom/client'

import { QueryClient, QueryClientProvider, QueryObserver, focusManager, onlineManager } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api, { AUTH_SESSION_ID_KEY, endAuthSession, getAuthSessionGeneration, startAuthSession } from '../../api.js'
import ProtectedRoute from '../../components/routing/ProtectedRoute.jsx'
import { AuthContext } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { additionalServiceKeys } from '../additionalServices/utils/additionalServices.queries.js'
import { orderKeys } from '../orders/utils/orders.queries.js'
import { repairRequestsKeys } from '../repairs/utils/repair.queries.js'

import NotificationSync from './NotificationSync.jsx'
import { readAllNotifications } from './notifications.api.js'
import { notificationKeys, useNotifications, useReadAllNotifications, useUnreadCount } from './notifications.queries.js'

let root, container, client, sockets, serverCount, reads
const advance = (ms = 100) => act(async () => vi.advanceTimersByTimeAsync(ms))
const scope = (userId) => ({ userId, generation: getAuthSessionGeneration() })
const creation = (entity) => ({
    type: 'notification.created',
    notification_id: 7,
    event_type: entity + '_created',
    entity_type: entity,
    entity_id: '13',
})

function login(id) {
    const payload = { token_type: 'access', exp: Math.floor(Date.now() / 1000) + 1800, user_id: id }
    startAuthSession(`header.${btoa(JSON.stringify(payload))}.test`, 'refresh')
}

function Observer() {
    const count = useUnreadCount()
    const history = useNotifications(1)
    const markAll = useReadAllNotifications()
    return (
        <button onClick={() => markAll.mutate()}>
            {count.data} / {history.data?.count}
        </button>
    )
}

function SyncHost() {
    const [version, setVersion] = useState(1)
    return (
        <>
            <NotificationSync key={version} />
            <input type="button" onClick={() => setVersion(version + 1)} />
        </>
    )
}

async function render(userId, hasPermission = () => true) {
    const auth = { user: userId ? { id: userId } : null, isAuthenticated: Boolean(userId), hasPermission }
    await act(async () =>
        root.render(
            <StrictMode>
                <QueryClientProvider client={client}>
                    <AuthContext.Provider value={auth}>
                        <SyncHost />
                        {userId && <Observer />}
                    </AuthContext.Provider>
                </QueryClientProvider>
            </StrictMode>,
        ),
    )
    await advance()
}

beforeEach(() => {
    vi.stubGlobal('localStorage', globalThis.jsdom.window.localStorage)
    vi.useFakeTimers()
    sockets = []
    vi.stubGlobal(
        'WebSocket',
        class {
            constructor() {
                sockets.push(this)
            }
            send = vi.fn()
            close = vi.fn()
            emit(message) {
                this.onmessage({ data: JSON.stringify(message) })
            }
            authenticate() {
                this.onopen()
                this.emit({ type: 'authenticated' })
            }
        },
    )
    container = document.createElement('div')
    root = createRoot(container)
    client = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity, refetchOnWindowFocus: false } },
    })
    serverCount = 5
    reads = vi.spyOn(api, 'get').mockImplementation(async (url) => ({
        data: url.endsWith('unread-count/') ? { unread_count: serverCount } : { count: 40, results: [] },
    }))
    login(1)
})

afterEach(async () => {
    await act(async () => root.unmount())
    client.clear()
    localStorage.clear()
    focusManager.setFocused(undefined)
    onlineManager.setOnline(true)
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    vi.useRealTimers()
})

it('shares a single connection through StrictMode and rerenders only inside the authenticated tree', async () => {
    endAuthSession()
    await render(null)
    expect(sockets).toHaveLength(0)
    expect(reads).not.toHaveBeenCalled()
    login(1)
    await render(1)
    await render(1)
    expect(sockets).toHaveLength(1)
    expect(container.textContent).toBe('5 / 40')
    serverCount = 12
    sockets[0].authenticate()
    await advance()
    expect(container.textContent).toBe('12 / 40')
    reads.mockClear()
    await advance(61000)
    expect(reads).not.toHaveBeenCalled()
})

const variants = {
    order: [orderKeys.list({ status: 'new' }), orderKeys.list({ dateFrom: '2026-01-01' })],
    repair: [repairRequestsKeys.list({ page: 2 }), repairRequestsKeys.list({ page: 1, status: 'open' })],
    additional_service: [additionalServiceKeys.list({}, 1), additionalServiceKeys.list({ status: 'open' }, 2)],
}
const untouched = () => [
    orderKeys.detail(7),
    orderKeys.resources(),
    repairRequestsKeys.detail(7),
    additionalServiceKeys.detail(7),
    ['clients', 'list'],
]
function seedLists() {
    for (const key of [...Object.values(variants).flat(), ...untouched()]) client.setQueryData(key, [])
}
function expectInvalidated(entities) {
    for (const [entity, keys] of Object.entries(variants)) {
        for (const key of keys) expect(client.getQueryState(key).isInvalidated).toBe(entities.includes(entity))
    }
    for (const key of untouched()) expect(client.getQueryState(key).isInvalidated).toBe(false)
}

it.each([
    ...Object.keys(variants).map((entity) => [entity, creation(entity), [entity]]),
    ['read', { type: 'notification.read', notification_id: 7 }, []],
    ['read-all', { type: 'notifications.read_all' }, []],
])(
    'coalesces duplicate %s signals, fetches actual totals and invalidates only matching lists',
    async (_, event, expected) => {
        await render(1)
        sockets[0].authenticate()
        await advance()
        seedLists()
        const inactivePage = notificationKeys.list(scope(1), 2, false)
        client.setQueryData(inactivePage, { results: [] })
        reads.mockClear()
        serverCount = 24
        sockets[0].emit(event)
        sockets[0].emit(event)
        await advance()
        expect(container.textContent).toBe('24 / 40')
        expect(reads).toHaveBeenCalledTimes(2)
        expect(client.getQueryState(inactivePage).isInvalidated).toBe(true)
        expectInvalidated(expected)
    },
)

it('recovers missed state after a new ack, respecting updated permissions', async () => {
    await render(1)
    sockets[0].authenticate()
    await advance()
    seedLists()
    await render(1, (permission) => permission !== PERMISSIONS.repairRequests.view)
    sockets[0].onclose({ code: 1011 })
    await advance(1100)
    expectInvalidated([])
    serverCount = 9
    sockets[1].authenticate()
    await advance()
    expectInvalidated(['order', 'additional_service'])
    expect(container.textContent).toBe('9 / 40')
})

it('uses REST after a failed socket, defers hidden work and stops on logout', async () => {
    await render(1)
    sockets[0].onclose({ code: 4403 })
    reads.mockClear()
    serverCount = 8
    await advance(60000)
    expect(container.textContent).toBe('8 / 40')
    reads.mockClear()
    focusManager.setFocused(false)
    await advance(120000)
    expect(reads).not.toHaveBeenCalled()
    focusManager.setFocused(true)
    await advance()
    expect(reads).toHaveBeenCalledTimes(2)
    reads.mockClear()
    endAuthSession()
    await render(null)
    await advance(120000)
    expect(reads).not.toHaveBeenCalled()
    expect(client.getQueriesData({ queryKey: ['notifications'] })).toEqual([])
})

it('isolates a replacement account from old fetches, mutations and queued or stale signals', async () => {
    await render(1)
    sockets[0].authenticate()
    await advance()
    const old = scope(1)
    const stale = sockets[0].onmessage
    const post = Promise.withResolvers()
    vi.spyOn(api, 'post').mockReturnValue(post.promise)
    await act(async () => container.querySelector('button').click())
    const late = Promise.withResolvers()
    reads.mockReturnValueOnce(late.promise)
    void client.invalidateQueries({ queryKey: notificationKeys.count(old) })
    const signal = reads.mock.lastCall[1].signal
    sockets[0].emit(creation('order'))
    login(2)
    serverCount = 2
    await render(2)
    expect(signal.aborted).toBe(true)
    expect(sockets[0].close).toHaveBeenCalled()
    expect(sockets).toHaveLength(2)
    expect(client.getQueriesData({ queryKey: notificationKeys.all(old) })).toEqual([])
    seedLists()
    reads.mockClear()
    stale({ data: JSON.stringify(creation('repair')) })
    late.resolve({ data: { unread_count: 789 } })
    post.resolve({ data: { updated_count: 5 } })
    await advance()
    expectInvalidated([])
    expect(reads).not.toHaveBeenCalled()
    expect(container.textContent).toBe('2 / 40')
})

it('finishes a slow first count and refreshes once for all signals received during it', async () => {
    const pending = Promise.withResolvers()
    const get = reads.getMockImplementation()
    reads.mockImplementation((url, config) => (url.endsWith('unread-count/') ? pending.promise : get(url, config)))
    await render(1)
    const first = reads.mock.calls.at(-2)[1].signal
    expect(first.aborted).toBe(false)
    reads.mockImplementation(get)
    sockets[0].authenticate()
    reads.mockClear()
    for (let i = 0; i < 6; i++) {
        sockets[0].emit(creation('order'))
        await advance(80)
    }
    expect(first.aborted).toBe(false)
    expect(reads.mock.calls.every(([url]) => !url.endsWith('unread-count/'))).toBe(true)
    pending.resolve({ data: { unread_count: 3 } })
    await advance()
    expect(reads.mock.calls.filter(([url]) => url.endsWith('unread-count/'))).toHaveLength(1)
    expect(container.textContent).toBe('5 / 40')
})

it('lets slow history and list requests finish during sustained events and catches up independently', async () => {
    await render(1)
    sockets[0].authenticate()
    await advance()
    seedLists()
    const key = variants.order[0]
    const list = []
    const history = []
    const slow = (requests, signal, data) => {
        const request = Promise.withResolvers()
        requests.push({ signal, finish: () => request.resolve(data) })
        return request.promise
    }
    const get = reads.getMockImplementation()
    reads.mockImplementation((url, config) =>
        url.endsWith('unread-count/')
            ? get(url, config)
            : slow(history, config.signal, { data: { count: serverCount, results: [] } }),
    )
    const stop = new QueryObserver(client, {
        queryKey: key,
        queryFn: ({ signal }) => slow(list, signal, [serverCount]),
        staleTime: Infinity,
    }).subscribe(() => {})
    try {
        for (let n = 1; n <= 8; n++) {
            serverCount = n
            sockets[0].emit(creation('order'))
            await advance(80)
            if (n === 4) {
                expect(list).toHaveLength(1)
                list[0].finish()
                await advance(1)
                expect(client.getQueryData(key)).toEqual([1])
            }
        }
        expect(list).toHaveLength(2)
        expect(history).toHaveLength(1)
        await advance(1) // Flush the count observer after the last 80 ms batch.
        expect(container.textContent).toBe('8 / 40')
        history[0].finish()
        list[1].finish()
        await advance()
        expect(container.textContent).toBe('8 / 1')
        expect(client.getQueryData(key)).toEqual([4])
        history[1].finish()
        list[2].finish()
        await advance()
        expect(history).toHaveLength(2)
        expect(list).toHaveLength(3)
        expect([...history, ...list].every(({ signal }) => !signal.aborted)).toBe(true)
        expect(container.textContent).toBe('8 / 8')
        expect(client.getQueryData(key)).toEqual([8])
    } finally {
        stop()
    }
})

it('rechecks list permissions before a trailing refresh', async () => {
    await render(1)
    seedLists()
    const pending = Promise.withResolvers()
    const queryFn = vi.fn(() => pending.promise)
    const stop = new QueryObserver(client, {
        queryKey: variants.repair[0],
        queryFn,
        staleTime: Infinity,
    }).subscribe(() => {})
    try {
        sockets[0].authenticate()
        sockets[0].emit(creation('repair'))
        await advance()
        await render(1, () => false)
        pending.resolve([])
        await advance()
        expect(queryFn).toHaveBeenCalledOnce()
    } finally {
        stop()
    }
})

it('drops queued refreshes on logout and aborts active personal requests', async () => {
    await render(1)
    const late = Promise.withResolvers()
    reads.mockClear().mockReturnValue(late.promise)
    sockets[0].authenticate()
    sockets[0].emit(creation('order'))
    await advance()
    expect(reads).toHaveBeenCalledTimes(2)
    endAuthSession()
    await render(null)
    for (const [, { signal }] of reads.mock.calls) expect(signal.aborted).toBe(true)
    late.resolve({ data: { unread_count: 99, results: [] } })
    await advance()
    expect(reads).toHaveBeenCalledTimes(2)
    expect(client.getQueriesData({ queryKey: ['notifications'] })).toEqual([])
})

it('asks AuthProvider to verify rejected refresh credentials but leaves ordinary 403s local', async () => {
    const me = ['users', 'me']
    client.setQueryData(me, { id: 1 })
    reads.mockRejectedValue({ response: { status: 403 }, config: { url: '/api/notifications/' } })
    await render(1)
    expect(client.getQueryState(me).isInvalidated).toBe(false)
    reads.mockRejectedValue({ response: { status: 401 }, config: { url: '/api/auth/token/refresh/' } })
    sockets[0].authenticate()
    await advance()
    expect(client.getQueryState(me).isInvalidated).toBe(true)
})

it('keeps existing observers subscribed if only the socket component remounts', async () => {
    await render(1)
    sockets[0].authenticate()
    await advance()
    await act(async () => container.querySelector('input').click())
    expect(sockets[0].close).toHaveBeenCalled()
    serverCount = 32
    sockets[1].authenticate()
    await advance()
    expect(container.textContent).toBe('32 / 40')
})

it('reconciles immediately on ack and every five minutes even without signals', async () => {
    await render(1, (permission) => permission !== PERMISSIONS.repairRequests.view)
    seedLists()
    reads.mockClear()
    sockets[0].authenticate()
    expectInvalidated(['order', 'additional_service'])
    expect(reads).toHaveBeenCalledTimes(2)
    seedLists()
    reads.mockClear()
    await advance(299_999)
    expect(reads).not.toHaveBeenCalled()
    expectInvalidated([])
    await advance(1)
    expectInvalidated(['order', 'additional_service'])
    expect(reads).toHaveBeenCalledTimes(2)
    await advance(300_000)
    expect(reads).toHaveBeenCalledTimes(4)
})

it('switches cadence on disconnect and reauthentication without leaving old intervals', async () => {
    await render(1)
    sockets[0].authenticate()
    await advance(59_000)
    sockets[0].onclose({ code: 1011 })
    await advance(1100)
    sockets[1].authenticate()
    reads.mockClear()
    await advance(299_999)
    expect(reads).not.toHaveBeenCalled()
    await advance(1)
    expect(reads).toHaveBeenCalledTimes(2)
    sockets[1].onclose({ code: 4403 })
    reads.mockClear()
    await advance(59_999)
    expect(reads).not.toHaveBeenCalled()
    await advance(1)
    expect(reads).toHaveBeenCalledTimes(2)
    await advance(240_000)
    expect(reads).toHaveBeenCalledTimes(10)
    expect(sockets).toHaveLength(2)
})

it('refreshes only active authorized lists each minute while disconnected', async () => {
    await render(1, (permission) => permission !== PERMISSIONS.orders.view)
    sockets[0].onclose({ code: 4403 })
    seedLists()
    const active = vi.fn(async () => [])
    const denied = vi.fn(async () => [])
    const inactive = vi.fn(async () => [])
    const observe = (queryKey, queryFn) =>
        new QueryObserver(client, { queryKey, queryFn, staleTime: Infinity }).subscribe(() => {})
    const stopActive = observe(variants.repair[0], active)
    const stopDenied = observe(variants.order[0], denied)
    observe(variants.additional_service[1], inactive)()
    try {
        await advance(60_000)
        expect(active).toHaveBeenCalledOnce()
        expect(denied).not.toHaveBeenCalled()
        expect(inactive).not.toHaveBeenCalled()
        expect(client.getQueryState(variants.repair[1]).isInvalidated).toBe(true)
        expect(client.getQueryState(variants.additional_service[1]).isInvalidated).toBe(true)
        for (const key of [...untouched(), ...variants.order])
            expect(client.getQueryState(key).isInvalidated).toBe(false)
    } finally {
        stopActive()
        stopDenied()
    }
})

it('skips offline and hidden reconciliation and catches up on visibility without a second event flush', async () => {
    await render(1, (permission) => permission === PERMISSIONS.orders.view)
    sockets[0].authenticate()
    await advance()
    reads.mockClear()
    seedLists()
    onlineManager.setOnline(false)
    await advance(300_000)
    expectInvalidated([])
    expect(reads).not.toHaveBeenCalled()
    onlineManager.setOnline(true)
    await advance()
    reads.mockClear()
    sockets[0].emit(creation('order'))
    focusManager.setFocused(false)
    await advance(300_000)
    expectInvalidated([])
    expect(reads).not.toHaveBeenCalled()
    focusManager.setFocused(true)
    expectInvalidated(['order'])
    expect(reads).toHaveBeenCalledTimes(2)
    await advance()
    expect(reads).toHaveBeenCalledTimes(2)
})

it('remounts the private tree for a new login by the same user and rejects a delayed old mutation', async () => {
    const auth = { user: { id: 1 }, isAuthenticated: true, hasPermission: () => true }
    const post = vi.spyOn(api, 'post').mockResolvedValue({ data: { updated_count: 1 } })
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <ProtectedRoute>
                    <AuthContext.Provider value={auth}>
                        <NotificationSync />
                        <Observer />
                    </AuthContext.Provider>
                </ProtectedRoute>
            </QueryClientProvider>,
        ),
    )
    await advance()
    const old = scope(1)
    const button = container.querySelector('button')
    const gate = Promise.withResolvers()
    client.getMutationCache().config.onMutate = () => gate.promise
    await act(async () => button.click())
    const [delayed] = client.getMutationCache().getAll()
    expect(delayed.state.status).toBe('pending')
    login(1)
    await act(async () => {
        window.dispatchEvent(
            new StorageEvent('storage', {
                key: AUTH_SESSION_ID_KEY,
                newValue: localStorage.getItem(AUTH_SESSION_ID_KEY),
            }),
        )
    })
    expect(container.querySelector('button')).not.toBe(button)
    expect(sockets[0].close).toHaveBeenCalledOnce()
    expect(sockets).toHaveLength(2)
    gate.resolve()
    await advance()
    expect(delayed.state.error.message).toBe('Сессия изменилась.')
    expect(post).not.toHaveBeenCalled()
    expect(client.getQueriesData({ queryKey: notificationKeys.all(old) })).toEqual([])
    expect(client.getQueryData(notificationKeys.count(scope(1)))).toBe(5)
    sockets[1].authenticate()
    reads.mockClear()
    await advance(60_000)
    expect(reads).not.toHaveBeenCalled()
})

it('never attaches replacement credentials to a read-all already handed to Axios', async () => {
    const previous = api.defaults.adapter
    const dispatched = []
    api.defaults.adapter = async (config) => {
        dispatched.push(config.headers.Authorization)
        return { config, status: 200, data: { updated_count: 1 } }
    }
    try {
        const pending = readAllNotifications()
        startAuthSession('replacement-access', 'replacement-refresh')
        await expect(pending).rejects.toMatchObject({ code: 'AUTH_SESSION_CHANGED' })
        expect(dispatched).not.toContain('Bearer replacement-access')
    } finally {
        api.defaults.adapter = previous
    }
})
