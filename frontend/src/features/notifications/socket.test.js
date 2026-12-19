import { AxiosError } from 'axios'
import { afterAll, afterEach, beforeEach, expect, it, vi } from 'vitest'

import api, { endAuthSession, getAuthSessionGeneration, startAuthSession } from '../../api.js'
import { ACCESS_TOKEN, REFRESH_TOKEN } from '../../constants.js'

import { connectNotifications } from './socket.js'

const adapter = api.defaults.adapter
const access = (seconds = 1800, token_type = 'access') =>
    `header.${btoa(JSON.stringify({ exp: Date.now() / 1000 + seconds, token_type }))}.signature`
const response = (config) => ({ config, status: 200, data: { access: access(), refresh: 'rotated' } })
const unauthorized = (config) => new AxiosError('Unauthorized', 'ERR_BAD_REQUEST', config, null, { status: 401 })
const ack = { type: 'authenticated' }
const read = { type: 'notification.read', notification_id: 17 }
const created = {
    type: 'notification.created',
    notification_id: 17,
    entity_type: 'order',
    event_type: 'order_created',
    entity_id: '42',
}

let sockets
let handlers
let dispose

class MockSocket {
    constructor(url) {
        this.url = url
        sockets.push(this)
    }

    send = vi.fn()
    close = vi.fn()

    receive(message) {
        this.onmessage({ data: JSON.stringify(message) })
    }

    authenticate() {
        this.onopen()
        this.receive(ack)
    }
}

async function start() {
    dispose = connectNotifications({ ...handlers, generation: getAuthSessionGeneration() })
    await vi.advanceTimersByTimeAsync(0)
    return sockets[0]
}

beforeEach(() => {
    vi.useFakeTimers()
    vi.spyOn(Math, 'random').mockReturnValue(0)
    vi.stubGlobal('WebSocket', MockSocket)
    sockets = []
    handlers = { onAuthenticated: vi.fn(), onDisconnected: vi.fn(), onEvent: vi.fn() }
    api.defaults.adapter = vi.fn(async (config) => response(config))
    startAuthSession(access(), 'private-refresh')
})

afterEach(() => {
    dispose?.()
    localStorage.clear()
    api.defaults.adapter = adapter
    vi.restoreAllMocks()
    vi.useRealTimers()
})
afterAll(() => vi.unstubAllGlobals())

it('does not open a socket without credentials', async () => {
    endAuthSession()
    await start()
    expect(api.defaults.adapter).not.toHaveBeenCalled()
    expect(sockets).toHaveLength(0)
})

it('uses WSS on HTTPS and discards page paths and query parameters', async () => {
    const url = window.location.href
    try {
        globalThis.jsdom.reconfigure({ url: 'https://mixity.test:8443/orders/6?filter=7' })
        const ws = await start()
        expect(ws.url).toBe('wss://mixity.test:8443/ws/notifications/')
    } finally {
        globalThis.jsdom.reconfigure({ url })
    }
})

it('authenticates once on open using the latest access token and waits for acknowledgment', async () => {
    const ws = await start()
    expect(ws.url).toBe(`ws://${window.location.host}/ws/notifications/`)
    expect(ws.send).not.toHaveBeenCalled()
    const rotated = access(1700)
    localStorage.setItem(ACCESS_TOKEN, rotated)
    ws.onopen()
    expect(ws.send).toHaveBeenCalledExactlyOnceWith(JSON.stringify({ type: 'authenticate', token: rotated }))
    ws.receive(read)
    ws.receive({ ...ack, accepted: false })
    expect(handlers.onAuthenticated).not.toHaveBeenCalled()
    expect(handlers.onEvent).not.toHaveBeenCalled()
    ws.receive(ack)
    ws.receive(ack)
    expect(handlers.onAuthenticated).toHaveBeenCalledOnce()

    ws.onmessage({ data: new ArrayBuffer(4) })
    ws.onmessage({ data: '{' })
    for (const bad of [
        null,
        [],
        {},
        { type: 'unknown' },
        { ...read, notification_id: 0 },
        { ...read, notification_id: '17' },
        { ...created, entity_id: 42 },
        { ...created, entity_id: '../42' },
        { ...created, entity_type: 'repair' },
        { ...created, event_type: 'other_created', entity_type: 'other' },
    ])
        ws.receive(bad)
    expect(handlers.onEvent).not.toHaveBeenCalled()
    for (const message of [created, read, { type: 'notifications.read_all' }]) {
        ws.receive(message)
        expect(handlers.onEvent).toHaveBeenLastCalledWith(message)
    }
    expect(ws.send).toHaveBeenCalledOnce()
})

it('never sends a refresh token even if it is mistakenly stored as access', async () => {
    localStorage.setItem(ACCESS_TOKEN, access(3600, 'refresh'))
    const ws = await start()
    ws.onopen()
    expect(api.defaults.adapter).toHaveBeenCalledOnce()
    expect(JSON.parse(ws.send.mock.calls[0][0]).token).toBe(access())
})

it.each([1000, 1008, 1009, 4400, 4403, 4409])('stops after a normal or permanent close (%i)', async (code) => {
    const ws = await start()
    ws.authenticate()
    ws.onclose({ code })
    expect(handlers.onDisconnected).toHaveBeenCalledOnce()
    window.dispatchEvent(new Event('online'))
    await vi.runAllTimersAsync()
    expect(sockets).toHaveLength(1)
})

it('stops before sending an oversized authentication frame even if the transport would drop it', async () => {
    const ws = await start()
    localStorage.setItem(ACCESS_TOKEN, access() + 'a'.repeat(8192))
    ws.onopen()
    expect(ws.send).not.toHaveBeenCalled()
    expect(ws.close).toHaveBeenCalledOnce()
    window.dispatchEvent(new Event('online'))
    await vi.runAllTimersAsync()
    expect(sockets).toHaveLength(1)
    expect(api.defaults.adapter).not.toHaveBeenCalled()
})

async function expectRetry(delay) {
    const count = sockets.length
    await vi.advanceTimersByTimeAsync(delay - 1)
    expect(sockets).toHaveLength(count)
    await vi.advanceTimersByTimeAsync(1)
    expect(sockets).toHaveLength(count + 1)
    return sockets.at(-1)
}

it.each([1011, 4511])('retries authentication outages without refreshing JWT (%i)', async (code) => {
    const ws = await start()
    ws.onopen()
    ws.onclose({ code })
    const recovered = await expectRetry(750)
    recovered.authenticate()
    expect(handlers.onAuthenticated).toHaveBeenCalledOnce()
    expect(api.defaults.adapter).not.toHaveBeenCalled()
})

async function exhaustFastRetries() {
    const ws = await start()
    ws.authenticate()
    const stale = ws.onmessage
    ws.onclose({ code: 1011 })
    expect(handlers.onDisconnected).toHaveBeenCalledOnce()
    for (const delay of [750, 1500, 3000, 6000, 12000, 22500, 22500]) {
        const retry = await expectRetry(delay)
        retry.onopen()
        retry.onclose({ code: 1006 })
    }
    return stale
}

it('keeps probing after seven fast failures and resets backoff only on an authenticated acknowledgment', async () => {
    const stale = await exhaustFastRetries()
    const first = await expectRetry(54_000)
    first.onopen()
    vi.mocked(Math.random).mockReturnValueOnce(0.75)
    first.onclose({ code: 1011 })
    const second = await expectRetry(63_000)
    second.onopen()
    vi.mocked(Math.random).mockReturnValueOnce(0.5)
    second.onclose({ code: 4408 })
    const recovered = await expectRetry(60_000)
    recovered.authenticate()
    expect(handlers.onAuthenticated).toHaveBeenCalledTimes(2)
    stale({ data: JSON.stringify(read) })
    expect(handlers.onEvent).not.toHaveBeenCalled()
    recovered.receive(read)
    expect(handlers.onEvent).toHaveBeenCalledExactlyOnceWith(read)
    recovered.onclose({ code: 1011 })
    await expectRetry(750)
})

it('does not let network or visibility events bypass or restart a pending delay', async () => {
    await exhaustFastRetries()
    await vi.advanceTimersByTimeAsync(20_000)
    for (let i = 0; i < 3; i++) {
        window.dispatchEvent(new Event('offline'))
        window.dispatchEvent(new Event('online'))
        document.dispatchEvent(new Event('visibilitychange'))
    }
    expect(sockets).toHaveLength(8)
    const ws = await expectRetry(34_000)
    ws.authenticate()
    window.dispatchEvent(new Event('online'))
    expect(sockets).toHaveLength(9)
})

it('waits for visibility and connectivity if a slow retry falls due while unavailable', async () => {
    await exhaustFastRetries()
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    await vi.advanceTimersByTimeAsync(120_000)
    expect(sockets).toHaveLength(8)
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    window.dispatchEvent(new Event('offline'))
    hidden.mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(120_000)
    expect(sockets).toHaveLength(8)
    online.mockReturnValue(true)
    window.dispatchEvent(new Event('online'))
    window.dispatchEvent(new Event('online'))
    expect(sockets).toHaveLength(9)
    sockets.at(-1).authenticate()
    expect(handlers.onAuthenticated).toHaveBeenCalledTimes(2)
})

it('cancels the slow retry and all wake-up listeners when the session ends', async () => {
    await exhaustFastRetries()
    dispose()
    expect(vi.getTimerCount()).toBe(0)
    endAuthSession()
    window.dispatchEvent(new Event('online'))
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(120_000)
    expect(sockets).toHaveLength(8)
})

it('stops slow retries on policy rejection', async () => {
    await exhaustFastRetries()
    const ws = await expectRetry(54_000)
    ws.onclose({ code: 4403 })
    window.dispatchEvent(new Event('online'))
    await vi.advanceTimersByTimeAsync(120_000)
    expect(sockets).toHaveLength(9)
})

it('abandons stalled handshakes and missing acknowledgments', async () => {
    const ws = await start()
    await vi.advanceTimersByTimeAsync(15_000)
    expect(ws.close).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(750)
    sockets[1].onopen()
    await vi.advanceTimersByTimeAsync(5000)
    expect(sockets[1].close).toHaveBeenCalledOnce()
    expect(handlers.onAuthenticated).not.toHaveBeenCalled()
})

it('keeps an authenticated hidden tab subscribed and defers reconnection until visible', async () => {
    const ws = await start()
    ws.authenticate()
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    ws.receive(read)
    expect(handlers.onEvent).toHaveBeenCalledExactlyOnceWith(read)
    window.dispatchEvent(new Event('offline'))
    expect(ws.close).toHaveBeenCalledOnce()
    window.dispatchEvent(new Event('online'))
    expect(sockets).toHaveLength(1)
    hidden.mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    expect(sockets).toHaveLength(2)
})

it('recovers once from 4401 and stops on a second rejection', async () => {
    const ws = await start()
    ws.onopen()
    ws.onclose({ code: 4401 })
    await vi.advanceTimersByTimeAsync(750)
    sockets[1].onopen()
    expect(JSON.parse(sockets[1].send.mock.calls[0][0]).token).toBe(access())
    sockets[1].onclose({ code: 4401 })
    await vi.runAllTimersAsync()
    window.dispatchEvent(new Event('online'))
    expect(api.defaults.adapter).toHaveBeenCalledOnce()
    expect(sockets).toHaveLength(2)
})

it('uses an access token already rotated by another tab after 4401', async () => {
    const ws = await start()
    ws.onopen()
    ws.onclose({ code: 4401 })
    const rotated = access(1700)
    localStorage.setItem(ACCESS_TOKEN, rotated)
    await vi.advanceTimersByTimeAsync(750)
    sockets[1].onopen()
    expect(api.defaults.adapter).not.toHaveBeenCalled()
    expect(sockets[1].send).toHaveBeenCalledExactlyOnceWith(JSON.stringify({ type: 'authenticate', token: rotated }))
})

it('backs off after a temporary refresh failure before opening a socket', async () => {
    localStorage.setItem(ACCESS_TOKEN, access(-1))
    api.defaults.adapter.mockRejectedValueOnce(new Error('Network error'))
    await start()
    await vi.advanceTimersByTimeAsync(749)
    expect(sockets).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(1)
    expect(api.defaults.adapter).toHaveBeenCalledTimes(2)
    expect(sockets).toHaveLength(1)
})

it('stays on REST after refresh rejection without revoking shared credentials', async () => {
    api.defaults.adapter.mockImplementation(async (config) => {
        throw unauthorized(config)
    })
    const ws = await start()
    ws.onopen()
    ws.onclose({ code: 4401 })
    await vi.runAllTimersAsync()
    expect(api.defaults.adapter).toHaveBeenCalledOnce()
    expect(sockets).toHaveLength(1)
    expect(localStorage.getItem(REFRESH_TOKEN)).toBe('private-refresh')
})

it('shares a pending HTTP refresh with the socket when renewing 30 seconds before expiry', async () => {
    const pending = Promise.withResolvers()
    const ws = await start()
    ws.authenticate()
    const adapter = api.defaults.adapter.mockImplementation(async (config) => {
        if (config.url.endsWith('/refresh/')) {
            await pending.promise
            return response(config)
        }
        if (!config._retry) throw unauthorized(config)
        return { config, status: 200, data: {} }
    })
    const request = api.get('/api/orders/')
    await vi.advanceTimersByTimeAsync(1_770_000)
    expect(ws.close).toHaveBeenCalledOnce()
    expect(sockets).toHaveLength(1)
    pending.resolve()
    await request
    expect(adapter.mock.calls.map(([config]) => config.url)).toEqual([
        '/api/orders/',
        '/api/auth/token/refresh/',
        '/api/orders/',
    ])
    expect(sockets).toHaveLength(2)
    sockets[1].onopen()
    expect(JSON.parse(sockets[1].send.mock.calls[0][0]).token).toBe(access())
})

it('does not reopen or overwrite credentials after logout during token rotation', async () => {
    const pending = Promise.withResolvers()
    api.defaults.adapter.mockImplementation(async (config) => {
        await pending.promise
        return response(config)
    })
    localStorage.setItem(ACCESS_TOKEN, access(-1))
    await start()
    expect(api.defaults.adapter).toHaveBeenCalledOnce()
    endAuthSession()
    dispose()
    pending.resolve()
    await vi.advanceTimersByTimeAsync(0)
    expect(sockets).toHaveLength(0)
    expect(localStorage.getItem(ACCESS_TOKEN)).toBeNull()
})

it.each(['opening', 'authenticating', 'retrying'])('cleans up during %s and ignores late callbacks', async (phase) => {
    const ws = await start()
    const lateOpen = ws.onopen
    const lateMessage = ws.onmessage
    if (phase !== 'opening') ws.onopen()
    if (phase === 'retrying') ws.onclose({ code: 1006 })
    endAuthSession()
    startAuthSession(access(1700), 'another-account')
    lateOpen()
    lateMessage({ data: JSON.stringify(ack) })
    dispose()
    await vi.advanceTimersByTimeAsync(0) // Drain jsdom's queued storage events.
    expect(vi.getTimerCount()).toBe(0)
    expect(ws.close).toHaveBeenCalledOnce()
    expect(handlers.onAuthenticated).not.toHaveBeenCalled()
    window.dispatchEvent(new Event('online'))
    await vi.runAllTimersAsync()
    expect(sockets).toHaveLength(1)
})
