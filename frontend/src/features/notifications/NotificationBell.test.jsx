import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { QueryClient, QueryClientProvider, defaultScheduler, notifyManager, onlineManager } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api, { startAuthSession } from '../../api.js'
import GlobalApiErrorSnackbar from '../../components/ui/feedback/GlobalApiErrorSnackbar.jsx'
import TopBar from '../../layouts/TopBar.jsx'
import { AuthContext } from '../../pages/auth/context/useAuth.js'

import NotificationBell from './NotificationBell.jsx'

const base = '/api/notifications/'
const countUrl = base + 'unread-count/'
const item = {
    id: 12,
    entity_type: 'order',
    entity_id: '42',
    title: 'Новая заявка на поставку',
    message: 'Создана заявка №42.',
    created_at: '2026-04-02T10:20:00Z',
    is_read: false,
}

let root
let container
let client
let rows

const bell = () => container.querySelector('button[aria-haspopup="dialog"]')
const dialog = () => document.querySelector('[role="dialog"]')
const action = (label) =>
    [...dialog().querySelectorAll('button')].find(
        (button) => button.textContent === label || button.getAttribute('aria-label') === label,
    )
const firstRow = () => dialog().querySelector('li button')
const click = async (button) => act(async () => button.click())

function CurrentRoute() {
    return <output>{useLocation().pathname}</output>
}

async function renderBell(element = <NotificationBell />) {
    const auth = {
        user: { id: 3, username: 'viewer' },
        isAuthenticated: true,
        hasPermission: () => false,
        hasAnyPermission: () => false,
    }
    await act(async () => {
        root.render(
            <QueryClientProvider client={client}>
                <AuthContext.Provider value={auth}>
                    <MemoryRouter>
                        {element}
                        <CurrentRoute />
                    </MemoryRouter>
                    <GlobalApiErrorSnackbar />
                </AuthContext.Provider>
            </QueryClientProvider>,
        )
    })
}

beforeEach(() => {
    startAuthSession('access', 'refresh')
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    notifyManager.setScheduler(queueMicrotask)
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 40, 40))

    rows = [item]
    vi.spyOn(api, 'get').mockImplementation(async (url, { params }) => {
        const unread = rows.filter((entry) => !entry.is_read)
        if (url === countUrl) return { data: { unread_count: unread.length } }
        if (url !== base) throw new Error('Unexpected request')
        const filtered = params.is_read === false ? unread : rows
        const start = (params.page - 1) * 10
        if (start && start >= filtered.length) throw Object.assign(new Error(), { response: { status: 404 } })
        return {
            data: {
                count: filtered.length,
                results: filtered.slice(start, start + 10),
                next: start + 10 < filtered.length ? base + '?page=2' : null,
                previous: start ? base : null,
            },
        }
    })
    vi.spyOn(api, 'post').mockImplementation(async (url) => {
        const all = url === base + 'read-all/'
        rows = rows.map((row) => (all || url === base + row.id + '/read/' ? { ...row, is_read: true } : row))
        return { data: all ? { updated_count: rows.length } : rows[0] }
    })
})

afterEach(async () => {
    await act(async () => root.unmount())
    client.clear()
    onlineManager.setOnline(true)
    container.remove()
    localStorage.clear()
    notifyManager.setScheduler(defaultScheduler)
    vi.restoreAllMocks()
})

it('shows only the server count in the TopBar until opened, with the full number accessible', async () => {
    api.get.mockResolvedValueOnce({ data: { unread_count: 123 } })
    await renderBell(<TopBar />)
    expect(bell().textContent).toBe('99+')
    expect(bell().getAttribute('aria-label')).toContain('123')
    expect(bell().tabIndex).toBe(0)
    expect(api.get).toHaveBeenCalledTimes(1)
    expect(api.get.mock.calls[0][0]).toBe(countUrl)
    expect(dialog()).toBeNull()
})

it('hides a zero count, shows empty history and closes with Escape, returning focus', async () => {
    rows = []
    await renderBell()
    expect(bell().textContent).toBe('')
    await act(async () => bell().focus())
    await click(bell())
    expect(bell().getAttribute('aria-expanded')).toBe('true')
    expect(dialog().textContent).toContain('Уведомлений пока нет')
    expect(action('Прочитать все').disabled).toBe(true)
    await act(async () => {
        dialog().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    expect(bell().getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(bell())
})

it('keeps server ordering, displays timestamps and distinguishes unread text without marking it read on open', async () => {
    rows.push({ ...item, id: 11, is_read: true, title: 'Ранее' })
    await renderBell()
    await click(bell())
    expect(dialog().querySelector('h2').textContent).toBe('Уведомления')
    const [unread, read] = dialog().querySelectorAll('li')
    expect(unread.textContent).toContain(item.title)
    expect(unread.textContent).toContain(item.message)
    expect(unread.querySelector('time').textContent).toMatch(/\d+\.\d+\.\d+.*\d+:\d+/)
    expect(unread.textContent).toContain('Новое')
    expect(read.textContent).toContain('Ранее')
    expect(read.textContent).not.toContain('Новое')
    expect(api.post).not.toHaveBeenCalled()
    await click(action('Закрыть уведомления'))
    expect(bell().getAttribute('aria-expanded')).toBe('false')
})

it('paginates and resets to page one when the read filter changes', async () => {
    rows = Array.from({ length: 11 }, (_, i) => ({
        ...item,
        id: 11 - i,
        title: 'Заявка ' + (11 - i),
        is_read: i !== 0,
    }))
    await renderBell()
    await click(bell())
    await click(action('Следующая страница'))
    expect(dialog().querySelectorAll('li')).toHaveLength(1)
    expect(firstRow().textContent).toContain('Заявка 1')
    expect(action('Следующая страница').disabled).toBe(true)
    await click(action('Непрочитанные'))
    expect(action('Непрочитанные').getAttribute('aria-pressed')).toBe('true')
    expect(api.get.mock.calls.at(-1)[1].params).toEqual({ page: 1, is_read: false })
    expect(dialog().querySelectorAll('li')).toHaveLength(1)
    expect(firstRow().textContent).toContain('Заявка 11')
    await click(action('Все'))
    expect(dialog().querySelectorAll('li')).toHaveLength(10)
})

it('recovers when marking all read removes the current page and refreshes the count', async () => {
    rows = Array.from({ length: 11 }, (_, id) => ({ ...item, id: id + 1 }))
    await renderBell()
    expect(bell().textContent).toBe('11')
    await click(bell())
    await click(action('Непрочитанные'))
    await click(action('Следующая страница'))
    expect(dialog().textContent).toContain('Страница 2')
    api.get.mockClear()
    await click(action('Прочитать все'))
    expect(api.post).toHaveBeenCalledWith(base + 'read-all/')
    expect(api.get.mock.calls.filter(([url]) => url === base).map(([, config]) => config.params)).toEqual([
        { page: 1, is_read: false },
    ])
    expect(api.get.mock.calls.filter(([url]) => url === countUrl)).toHaveLength(1)
    expect(dialog().textContent).toContain('Нет непрочитанных уведомлений')
    expect(action('Прочитать все').disabled).toBe(true)
    expect(bell().textContent).toBe('')
})

it('restores unread page two after a failed bulk read and keeps the error visible', async () => {
    rows = Array.from({ length: 11 }, (_, id) => ({ ...item, id: 11 - id, title: `Заявка №${11 - id}.` }))
    api.post.mockRejectedValueOnce(new Error())
    await renderBell()
    await click(bell())
    await click(action('Непрочитанные'))
    await click(action('Следующая страница'))
    expect(firstRow().textContent).toContain('Заявка №1.')
    await click(action('Прочитать все'))

    expect(dialog().querySelector('[role="alert"]').textContent).toContain('Не удалось прочитать все')
    expect(dialog().textContent).toContain('Страница 2')
    expect(dialog().querySelectorAll('li')).toHaveLength(1)
    expect(firstRow().textContent).toContain('Заявка №1.')
    expect(bell().textContent).toBe('11')
})

it('keeps all-history pagination on page two when marking notifications read', async () => {
    rows = Array.from({ length: 11 }, (_, id) => ({ ...item, id: id + 1 }))
    await renderBell()
    await click(bell())
    await click(action('Следующая страница'))
    api.get.mockClear()
    await click(action('Прочитать все'))

    expect(dialog().textContent).toContain('Страница 2')
    expect(dialog().querySelectorAll('li')).toHaveLength(1)
    expect(firstRow().textContent).not.toContain('Новое')
    expect(
        api.get.mock.calls.some(
            ([url, config]) => url === base && config.params.page === 2 && !('is_read' in config.params),
        ),
    ).toBe(true)
})

it('keeps a notification that arrives during bulk reading visible from the server refresh', async () => {
    rows = Array.from({ length: 11 }, (_, id) => ({ ...item, id: id + 1 }))
    let finishReadAll
    api.post.mockImplementationOnce(async () => {
        rows = rows.map((row) => ({ ...row, is_read: true }))
        rows.push({ ...item, id: 99, title: 'Поступило во время чтения' })
        await new Promise((resolve) => {
            finishReadAll = resolve
        })
        return { data: { updated_count: 11 } }
    })

    await renderBell()
    await click(bell())
    await click(action('Непрочитанные'))
    await click(action('Следующая страница'))
    api.get.mockClear()
    await click(action('Прочитать все'))

    expect(action('Все').disabled).toBe(true)
    expect(action('Следующая страница').disabled).toBe(true)
    expect(api.get.mock.calls.filter(([url]) => url === base)).toHaveLength(0)
    expect(bell().textContent).toBe('11')

    // A socket invalidation while the POST is pending must skip the obsolete page.
    await act(async () => {
        await client.invalidateQueries({ queryKey: ['notifications'] })
    })
    expect(api.get.mock.calls.filter(([url]) => url === base)).toHaveLength(0)
    expect(bell().textContent).toBe('1')

    await act(async () => {
        finishReadAll()
        await Promise.resolve()
    })

    expect(api.get.mock.calls.filter(([url]) => url === base).map(([, config]) => config.params)).toEqual([
        { page: 1, is_read: false },
    ])
    expect(dialog().textContent).toContain('Поступило во время чтения')
    expect(bell().textContent).toBe('1')
    expect(rows.find((row) => row.id === 99)?.is_read).toBe(false)
})

it('recovers from a cross-tab unread page 404 without retrying the invalid page', async () => {
    rows = Array.from({ length: 11 }, (_, id) => ({ ...item, id: id + 1 }))
    client.setDefaultOptions({ queries: { retry: 1, retryDelay: 0 } })
    await renderBell()
    await click(bell())
    await click(action('Непрочитанные'))
    await click(action('Следующая страница'))
    expect(dialog().textContent).toContain('Страница 2')

    rows = rows.map((row) => ({ ...row, is_read: true }))
    await act(async () => {
        await client.invalidateQueries({ queryKey: ['notifications'] })
    })

    const unreadPageTwoRequests = api.get.mock.calls.filter(
        ([url, config]) => url === base && config.params.page === 2 && config.params.is_read === false,
    )
    expect(unreadPageTwoRequests).toHaveLength(2)
    expect(dialog().textContent).toContain('Нет непрочитанных уведомлений')
    expect(firstRow()).toBeNull()
    expect(dialog().textContent).not.toContain('Страница')
    expect(action('Предыдущая страница')).toBeUndefined()
    expect(action('Следующая страница')).toBeUndefined()
    expect(bell().textContent).toBe('')
})

it('refreshes a cached zero count on open and allows marking a newly arrived row read', async () => {
    rows = []
    await renderBell()
    rows.push(item)
    await click(bell())
    expect(bell().textContent).toBe('1')
    expect(action('Прочитать все').disabled).toBe(false)
    await click(action('Прочитать все'))
    expect(rows[0].is_read).toBe(true)
})

it('keeps bulk read available when fresh unread history contradicts the zero badge', async () => {
    const get = api.get.getMockImplementation()
    api.get.mockImplementation((url, config) =>
        url === countUrl ? Promise.resolve({ data: { unread_count: 0 } }) : get(url, config),
    )
    await renderBell()
    await click(bell())
    expect(firstRow().textContent).toContain('Новое')
    await click(action('Прочитать все'))
    expect(rows[0].is_read).toBe(true)
})

it('disables bulk read offline and never replays an offline click on later arrivals', async () => {
    await renderBell()
    await click(bell())
    await act(async () => onlineManager.setOnline(false))
    expect(action('Прочитать все').disabled).toBe(true)
    await click(action('Прочитать все'))
    expect(client.getMutationCache().getAll()).toHaveLength(0)
    rows.push({ ...item, id: 13 })
    await act(async () => onlineManager.setOnline(true))
    expect(api.post).not.toHaveBeenCalled()
    expect(rows.every((row) => !row.is_read)).toBe(true)
    expect(action('Прочитать все').disabled).toBe(false)
})

it('fails instead of pausing if connectivity drops between bulk click and dispatch', async () => {
    await renderBell()
    await click(bell())
    await act(async () => {
        action('Прочитать все').click()
        onlineManager.setOnline(false)
    })
    const [mutation] = client.getMutationCache().getAll()
    expect(mutation.state.status).toBe('error')
    expect(mutation.state.isPaused).toBe(false)
    rows.push({ ...item, id: 13 })
    await act(async () => onlineManager.setOnline(true))
    expect(api.post).not.toHaveBeenCalled()
    expect(rows.every((row) => !row.is_read)).toBe(true)
    await click(action('Прочитать все'))
    expect(api.post).toHaveBeenCalledOnce()
})

it('keeps a failed mark-all action available for retry', async () => {
    api.post.mockRejectedValueOnce(new Error())
    await renderBell()
    await click(bell())
    await click(action('Прочитать все'))
    expect(dialog().querySelector('[role="alert"]').textContent).toContain('Не удалось прочитать все')
    await click(action('Прочитать все'))
    expect(dialog().querySelector('[role="alert"]')).toBeNull()
    expect(bell().textContent).toBe('')
})

it.each([
    ['order', '/orders/42'],
    ['repair', '/repair/requests/42'],
    ['additional_service', '/additional-services/42'],
])('opens the %s request and marks the selected notification read', async (entity_type, path) => {
    rows = [{ ...item, entity_type }]
    await renderBell()
    await click(bell())
    await click(firstRow())
    expect(api.post).toHaveBeenCalledWith(base + '12/read/')
    expect(bell().getAttribute('aria-expanded')).toBe('false')
    expect(container.querySelector('output').textContent).toBe(path)
    expect(bell().textContent).toBe('')
})

it('opens the request even if the read mutation fails and reports the failure', async () => {
    api.post.mockRejectedValueOnce(new Error())
    await renderBell()
    await click(bell())
    await click(firstRow())
    expect(container.querySelector('output').textContent).toBe('/orders/42')
    expect(document.querySelector('[role="alert"]')).not.toBeNull()
    expect(bell().textContent).toBe('1')
})

it('reopens an already read item without another write', async () => {
    rows = [{ ...item, is_read: true }]
    await renderBell()
    await click(bell())
    await click(firstRow())
    expect(container.querySelector('output').textContent).toBe('/orders/42')
    expect(api.post).not.toHaveBeenCalled()
})

it.each([
    ['unsupported', '42'],
    ['order', '../login'],
])('keeps %s / %s readable without navigating', async (entity_type, entity_id) => {
    rows = [{ ...item, entity_type, entity_id, message: '<img src="x" />', url: 'https://other.invalid' }]
    await renderBell()
    await click(bell())
    expect(firstRow().textContent).toContain(rows[0].message)
    expect(firstRow().querySelector('img')).toBeNull()
    await click(firstRow())
    expect(api.post).toHaveBeenCalledWith(base + '12/read/')
    expect(firstRow().textContent).not.toContain('Новое')
    expect(container.querySelector('output').textContent).toBe('/')
})

it('shows pending history followed by a retryable error', async () => {
    await renderBell()
    const pending = Promise.withResolvers()
    const get = api.get.getMockImplementation()
    api.get.mockImplementation((url, config) => (url === base ? pending.promise : get(url, config)))
    await click(bell())
    expect(dialog().querySelector('[role="progressbar"]')).not.toBeNull()
    await act(async () => pending.reject(new Error()))
    api.get.mockImplementation(get)
    expect(dialog().querySelector('[role="alert"]').textContent).toContain('Не удалось загрузить уведомления')
    await click(action('Повторить'))
    expect(firstRow().textContent).toContain(item.title)
})

it('retries a failed count without blocking history', async () => {
    const get = api.get.getMockImplementation()
    api.get.mockImplementation((url, config) => (url === countUrl ? Promise.reject(new Error()) : get(url, config)))
    await renderBell()
    await click(bell())
    expect(firstRow().textContent).toContain(item.title)
    api.get.mockImplementation(get)
    await click(action('Повторить'))
    expect(bell().textContent).toBe('1')
    expect(dialog().querySelector('[role="alert"]')).toBeNull()
})
