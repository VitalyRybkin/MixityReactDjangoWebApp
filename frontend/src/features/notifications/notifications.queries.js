import { useEffect, useMemo } from 'react'

import { onlineManager, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { getAuthSessionGeneration, isInvalidRefreshError } from '../../api.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { notifyApiError } from '../../utils/apiError.js'
import { users } from '../common/common.queries.js'

import { fetchNotifications, fetchUnreadCount, readAllNotifications, readNotification } from './notifications.api.js'

export const notificationKeys = {
    all: (scope) => ['notifications', scope],
    list: (scope, page, isRead) => [...notificationKeys.all(scope), 'list', { page, isRead }],
    count: (scope) => [...notificationKeys.all(scope), 'unread-count'],
}

// ProtectedRoute remounts the private tree for each login, including a login
// by the same user. Token rotation leaves the generation unchanged.
export function useNotificationScope() {
    const { user, isAuthenticated } = useAuth()
    const userId = isAuthenticated ? user?.id : null
    return useMemo(() => (userId ? { userId, generation: getAuthSessionGeneration() } : null), [userId])
}

function usePersonalRequest() {
    const client = useQueryClient()
    const scope = useNotificationScope()
    const current = () => scope && scope.generation === getAuthSessionGeneration()

    async function inSession(request) {
        if (!current()) throw new Error('Сессия изменилась.')
        try {
            return await request()
        } catch (error) {
            // Let AuthProvider verify the session and handle cross-tab rotation
            // instead of polling with rejected credentials or logging out here.
            if (current() && isInvalidRefreshError(error)) {
                void client.invalidateQueries({ queryKey: users.me(), exact: true }, { cancelRefetch: false })
            }
            throw error
        }
    }

    return { client, scope, current, inSession }
}

export function useNotifications(page, isRead, enabled = true) {
    const { scope, inSession } = usePersonalRequest()
    return useQuery({
        queryKey: notificationKeys.list(scope, page, isRead),
        queryFn: ({ signal }) => inSession(() => fetchNotifications(page, isRead, signal)),
        enabled: Boolean(scope) && enabled,
        ...(page > 1 && { retry: (failureCount, error) => error?.response?.status !== 404 && failureCount < 1 }),
    })
}

export function useUnreadCount(panelOpen = false) {
    const { client, scope, inSession } = usePersonalRequest()
    useEffect(() => {
        if (scope && panelOpen) {
            void invalidateAfterChange(
                client,
                notificationKeys.count(scope),
                () => scope.generation === getAuthSessionGeneration(),
            )
        }
    }, [client, scope, panelOpen])
    return useQuery({
        queryKey: notificationKeys.count(scope),
        queryFn: ({ signal }) => inSession(() => fetchUnreadCount(signal)),
        enabled: Boolean(scope),
    })
}

// One follow-up per running request, even when socket and mutation signals overlap.
const trailing = new WeakMap()

export function invalidateAfterChange(client, queryKey, allowed) {
    const cache = client.getQueryCache()
    const followUps = cache.findAll({ queryKey, fetchStatus: 'fetching' }).map((query) => {
        const running = query.promise
        if (!running) return
        const queued = trailing.get(running)
        if (queued) {
            queued.allowed = allowed
            return queued.promise
        }
        const next = { allowed }
        const settled = () => {
            trailing.delete(running)
            if (next.allowed() && cache.get(query.queryHash) === query) {
                return client.invalidateQueries({ queryKey: query.queryKey, exact: true }, { cancelRefetch: false })
            }
        }
        next.promise = running.then(settled, settled)
        trailing.set(running, next)
        return next.promise
    })
    // Mark inactive pages stale too, but start requests only for idle, active observers.
    void client.invalidateQueries({ queryKey, refetchType: 'none' })
    const idle = client.refetchQueries({ queryKey, type: 'active', fetchStatus: 'idle' }, { cancelRefetch: false })
    return Promise.all([idle, ...followUps])
}

export const isOnline = () => onlineManager.isOnline() && navigator.onLine

function useReadMutation(action, request) {
    const { client, scope, current, inSession } = usePersonalRequest()
    return useMutation({
        // A pending mutation must keep the original session's callbacks when
        // its observer switches accounts.
        mutationKey: [...notificationKeys.all(scope), action],
        // Never pause a bulk write for replay against a later set of unread rows.
        ...(action === 'read-all' && { networkMode: 'always', retry: false }),
        mutationFn: async (id) => {
            if (action === 'read-all' && !isOnline()) throw new Error('Нет связи с сервером.')
            // Keep the returned personal record out of the mutation cache.
            await inSession(() => request(id))
        },
        onSuccess: () => {
            if (!current()) return
            return invalidateAfterChange(client, notificationKeys.all(scope), current)
        },
        onError: (error) => {
            // The individual click may have already navigated to a different layout.
            if (action === 'read' && current()) notifyApiError(error)
        },
    })
}

export const useReadNotification = () => useReadMutation('read', readNotification)
export const useReadAllNotifications = () => useReadMutation('read-all', readAllNotifications)
