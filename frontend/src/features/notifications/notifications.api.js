import api from '../../api.js'

const base = '/api/notifications/'

export async function fetchNotifications(page, isRead, signal) {
    const params = { page }
    if (isRead !== undefined) params.is_read = isRead
    const { data } = await api.get(base, { params, signal })
    return data
}

export async function fetchUnreadCount(signal) {
    const { data } = await api.get(`${base}unread-count/`, { signal })
    return data.unread_count
}

export async function readNotification(id) {
    if (!Number.isSafeInteger(id) || id < 1) throw new Error('Некорректный номер уведомления.')
    const { data } = await api.post(`${base}${id}/read/`)
    return data
}

export async function readAllNotifications() {
    const { data } = await api.post(`${base}read-all/`)
    return data
}
