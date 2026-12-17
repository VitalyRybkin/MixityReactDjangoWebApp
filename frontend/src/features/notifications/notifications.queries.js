import { useMemo } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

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

export function useNotifications(page, isRead) {
    const { scope, inSession } = usePersonalRequest()
    return useQuery({
        queryKey: notificationKeys.list(scope, page, isRead),
        queryFn: ({ signal }) => inSession(() => fetchNotifications(page, isRead, signal)),
        enabled: Boolean(scope),
    })
}

export function useUnreadCount() {
    const { scope, inSession } = usePersonalRequest()
    return useQuery({
        queryKey: notificationKeys.count(scope),
        queryFn: ({ signal }) => inSession(() => fetchUnreadCount(signal)),
        enabled: Boolean(scope),
    })
}

export function invalidateAfterChange(client, queryKey) {
    // Invalidation alone reuses an unfinished first load that may predate the event.
    void client.cancelQueries({
        queryKey,
        fetchStatus: 'fetching',
        predicate: (query) => query.state.data === undefined,
    })
    return client.invalidateQueries({ queryKey })
}

function useReadMutation(action, request) {
    const { client, scope, current, inSession } = usePersonalRequest()
    return useMutation({
        // A pending mutation must keep the original session's callbacks when
        // its observer switches accounts.
        mutationKey: [...notificationKeys.all(scope), action],
        mutationFn: async (id) => {
            // Keep the returned personal record out of the mutation cache.
            await inSession(() => request(id))
        },
        onSuccess: () => {
            if (!current()) return
            return invalidateAfterChange(client, notificationKeys.all(scope))
        },
        onError: (error) => {
            // The individual click may have already navigated to a different layout.
            if (action === 'read' && current()) notifyApiError(error)
        },
    })
}

export const useReadNotification = () => useReadMutation('read', readNotification)
export const useReadAllNotifications = () => useReadMutation('read-all', readAllNotifications)
