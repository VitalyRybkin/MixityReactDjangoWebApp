import { jwtDecode } from 'jwt-decode'

import { getAuthSessionGeneration, isInvalidRefreshError, refreshAccessToken } from '../../api.js'
import { ACCESS_TOKEN } from '../../constants.js'

const RENEW_EARLY_MS = 30_000
const FAST_RETRY_LIMIT = 7
const MAX_AUTH_BYTES = 8192
// Failed upgrades (including a denied Origin) may only surface as 1006 in browsers.
const TRANSIENT = new Set([1001, 1005, 1006, 1011, 1012, 1013, 1014, 4408, 4511])

function accessExpiry(token) {
    try {
        const { exp, token_type } = jwtDecode(token)
        return token_type === 'access' && Number.isFinite(exp) ? exp * 1000 : 0
    } catch {
        return 0
    }
}

function isSignal(message) {
    if (message?.type === 'notifications.read_all') return true
    if (!Number.isSafeInteger(message?.notification_id) || message.notification_id <= 0) return false
    if (message.type === 'notification.read') return true
    return (
        message.type === 'notification.created' &&
        ['order', 'repair', 'additional_service'].includes(message.entity_type) &&
        message.event_type === `${message.entity_type}_created` &&
        typeof message.entity_id === 'string' &&
        /^[1-9]\d*$/.test(message.entity_id)
    )
}

export function connectNotifications({ generation, onAuthenticated, onDisconnected, onEvent }) {
    let stopped = false
    let refreshing = false
    let authenticated = false
    let socket = null
    let timer = null
    let attempts = 0
    let rejectedToken
    let nextAuthRetry = 0

    const current = () => !stopped && getAuthSessionGeneration() === generation

    function disconnect() {
        // An offline event during backoff must not cancel the pending delay.
        if (!socket) return
        clearTimeout(timer)
        timer = null
        socket.onopen = socket.onmessage = socket.onclose = null
        socket.close()
        socket = null
        if (authenticated && current()) onDisconnected()
        authenticated = false
    }

    function stop() {
        stopped = true
        disconnect()
        clearTimeout(timer)
        window.removeEventListener('online', connect)
        window.removeEventListener('offline', disconnect)
        document.removeEventListener('visibilitychange', connect)
    }

    function retry() {
        disconnect()
        if (!current() || timer !== null) return
        // A server or proxy can recover without any browser network event.
        const delay =
            attempts < FAST_RETRY_LIMIT
                ? Math.min(1000 * 2 ** attempts, 30_000) * (0.75 + 0.25 * Math.random())
                : 54_000 + 12_000 * Math.random()
        attempts = Math.min(attempts + 1, FAST_RETRY_LIMIT)
        timer = setTimeout(() => {
            timer = null
            void connect()
        }, delay)
    }

    function open() {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
        try {
            socket = new WebSocket(`${protocol}//${window.location.host}/ws/notifications/`)
        } catch {
            // Unsupported browser or an explicit security/configuration failure.
            stop()
            return
        }

        const ws = socket
        const active = () => current() && ws === socket
        let sentToken
        timer = setTimeout(retry, 15_000)
        ws.onopen = () => {
            if (!active() || sentToken) return
            // REST or another tab may have rotated credentials during the handshake.
            sentToken = localStorage.getItem(ACCESS_TOKEN)
            if (accessExpiry(sentToken) <= Date.now()) return retry()
            const frame = JSON.stringify({ type: 'authenticate', token: sentToken })
            // The transport can drop oversized frames before the consumer can send 4409.
            if (new TextEncoder().encode(frame).length > MAX_AUTH_BYTES) return stop()
            clearTimeout(timer)
            timer = setTimeout(retry, 5000)
            ws.send(frame)
        }
        ws.onmessage = ({ data }) => {
            if (!active() || !sentToken || typeof data !== 'string') return
            let message
            try {
                message = JSON.parse(data)
            } catch {
                return
            }
            if (authenticated) {
                if (isSignal(message)) onEvent(message)
                return
            }
            if (message?.type !== 'authenticated' || Object.keys(message).length !== 1) return
            authenticated = true
            attempts = 0
            rejectedToken = undefined
            clearTimeout(timer)
            timer = setTimeout(
                () => {
                    disconnect()
                    void connect()
                },
                accessExpiry(sentToken) - Date.now() - RENEW_EARLY_MS,
            )
            onAuthenticated()
        }
        ws.onclose = ({ code }) => {
            if (!active()) return
            if (TRANSIENT.has(code)) return retry()
            if (code === 4401 && sentToken && !rejectedToken && Date.now() >= nextAuthRetry) {
                rejectedToken = sentToken
                nextAuthRetry = Date.now() + 60_000
                return retry()
            }
            // Normal close, policy failure, or repeated credential rejection.
            disconnect()
            stop()
        }
    }

    async function connect() {
        if (!current() || socket || refreshing || timer !== null) return
        if (document.hidden || !navigator.onLine) {
            document.addEventListener('visibilitychange', connect)
            return
        }
        document.removeEventListener('visibilitychange', connect)

        // Obtain credentials before the server starts its five-second auth deadline.
        const token = localStorage.getItem(ACCESS_TOKEN)
        if (token === rejectedToken || accessExpiry(token) <= Date.now() + RENEW_EARLY_MS) {
            refreshing = true
            try {
                await refreshAccessToken()
            } catch (error) {
                if (current() && !isInvalidRefreshError(error)) return retry()
                return stop()
            } finally {
                refreshing = false
            }
            if (!current()) return
            const latest = localStorage.getItem(ACCESS_TOKEN)
            if (latest === rejectedToken || accessExpiry(latest) <= Date.now() + RENEW_EARLY_MS) return stop()
            if (document.hidden || !navigator.onLine) return connect()
        }
        open()
    }

    window.addEventListener('online', connect)
    window.addEventListener('offline', disconnect)
    // Let StrictMode dispose of its first effect before allocating a socket.
    void Promise.resolve().then(connect)
    return stop
}
