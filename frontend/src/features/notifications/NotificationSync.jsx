import { useEffect, useRef } from 'react'

import { focusManager, useQueryClient } from '@tanstack/react-query'

import { getAuthSessionGeneration } from '../../api.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { additionalServiceKeys } from '../additionalServices/utils/additionalServices.queries.js'
import { orderKeys } from '../orders/utils/orders.queries.js'
import { repairRequestsKeys } from '../repairs/utils/repair.queries.js'

import { invalidateAfterChange, isOnline, notificationKeys, useNotificationScope } from './notifications.queries.js'
import { connectNotifications } from './socket.js'

const lists = new Map([
    ['order', { permission: PERMISSIONS.orders.view, key: orderKeys.lists() }],
    ['repair', { permission: PERMISSIONS.repairRequests.view, key: repairRequestsKeys.lists() }],
    ['additional_service', { permission: PERMISSIONS.additionalServices.view, key: additionalServiceKeys.lists() }],
])

// Mounted once above both layouts. The bell and panel observe the REST cache
// independently of this subscription.
export default function NotificationSync() {
    const client = useQueryClient()
    const scope = useNotificationScope()
    const { hasPermission } = useAuth()
    const canView = useRef(hasPermission)
    useEffect(() => {
        canView.current = hasPermission
    }, [hasPermission])

    useEffect(() => {
        if (!scope) return

        const personal = notificationKeys.all(scope)
        const pending = new Set()
        let flushTimer
        let periodicTimer
        let disposed = false
        const available = () =>
            !disposed && scope.generation === getAuthSessionGeneration() && focusManager.isFocused() && isOnline()

        function flush() {
            clearTimeout(flushTimer)
            flushTimer = undefined
            if (!available()) return
            void invalidateAfterChange(client, personal, available)
            for (const entity of pending) {
                const list = lists.get(entity)
                if (list && canView.current(list.permission)) {
                    void invalidateAfterChange(client, list.key, () => available() && canView.current(list.permission))
                }
            }
            pending.clear()
        }

        function reconcile() {
            if (!available()) return
            // A full refresh also covers any signals waiting in the current batch.
            for (const entity of lists.keys()) pending.add(entity)
            flush()
        }

        function setCadence(connected) {
            clearInterval(periodicTimer)
            periodicTimer = setInterval(reconcile, connected ? 300_000 : 60_000)
        }

        setCadence(false)
        const disconnect = connectNotifications({
            generation: scope.generation,
            onAuthenticated() {
                setCadence(true)
                reconcile()
            },
            onDisconnected() {
                setCadence(false)
            },
            onEvent(event) {
                if (event.type === 'notification.created') pending.add(event.entity_type)
                if (flushTimer === undefined && available()) flushTimer = setTimeout(flush, 80)
            },
        })

        const unsubscribe = focusManager.subscribe((focused) => {
            if (focused) reconcile()
        })

        return () => {
            disposed = true
            disconnect()
            unsubscribe()
            clearInterval(periodicTimer)
            clearTimeout(flushTimer)
            // Let the bell and panel unsubscribe first. A hot reload can
            // replace just this component while their observers remain live.
            queueMicrotask(() => client.removeQueries({ queryKey: personal, type: 'inactive' }))
        }
    }, [client, scope])

    return null
}
