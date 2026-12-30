import { Blob as NodeBlob } from 'node:buffer'

import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { createTheme, ThemeProvider } from '@mui/material/styles'
import { QueryClient, QueryClientProvider, defaultScheduler, notifyManager } from '@tanstack/react-query'
import { saveAs } from 'file-saver'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import api from '../../api.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { clientApiPaths } from '../clients/utils/clientApiPaths.js'

import RepairRequestListPage from './RepairRequestList.jsx'
import { exportRequestsToExcel } from './utils/exportRequests.js'
import { repairRequestsApiPaths } from './utils/repairApiPaths.js'
import { fetchExportRequests, fetchRepairRequests, repairRequestsKeys } from './utils/repair.queries.js'

vi.mock('../../api.js', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }))
vi.mock('file-saver', () => ({ saveAs: vi.fn() }))
vi.mock('../../pages/auth/context/useAuth.js', () => ({ useAuth: vi.fn() }))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('../customers/utils/customers.queries.js', () => ({
    useGetCustomers: () => ({ data: [] }),
    useGetCustomerObjects: () => ({ data: [] }),
}))
vi.mock('../../pages/utils/exportOrders.js', () => ({ formatFilteringDate: (date) => date || '' }))
vi.mock('./utils/exportRequests.js', () => ({ exportRequestsToExcel: vi.fn() }))

const browserBlob = globalThis.Blob
const LIST_URL = repairRequestsApiPaths.listCreate()
const deferredFilterTheme = createTheme({
    components: { MuiCollapse: { defaultProps: { mountOnEnter: true } } },
})
const request = (id) => ({
    id,
    request_date: '2026-11-16',
    construction_object: { id: 8, name: `Object ${id}`, customer: 7, customer_name: 'Customer', address: 'Address' },
    status: 'open',
    location: 'site',
    logistics_type: null,
    rental_contract: 9,
    repair_company: 10,
    repair_company_name: 'ООО Ремсервис',
    is_after_return: false,
    request_sum: '100.00',
    rebillable_sum: '0.00',
    has_rebillable_items: false,
})
const rebillableRequest = (id) => ({ ...request(id), has_rebillable_items: true, rebillable_sum: '25.00' })
const scenarios = [
    { ...rebillableRequest(1), logistics_type: 'delivery' },
    { ...rebillableRequest(2), logistics_type: 'pickup' },
    rebillableRequest(3),
    { ...rebillableRequest(4), location: 'workshop', is_after_return: true },
    { ...rebillableRequest(5), logistics_type: 'replacement' },
]
const journalPermissions = new Set([
    PERMISSIONS.repairRequests.view,
    PERMISSIONS.repairRequests.add,
    PERMISSIONS.repairRequests.delete,
    PERMISSIONS.repairRequests.export,
])
const deferred = () => {
    let resolve
    let reject
    const promise = new Promise((resolvePromise, rejectPromise) => {
        resolve = resolvePromise
        reject = rejectPromise
    })
    return { promise, resolve, reject }
}
const apiError = (status, detail, envelope = true) => ({
    response: { status, data: envelope ? { errors: { detail } } : { detail } },
})

let client
let container
let root
let serverRows
let respondToList
let respondToDetail
let respondToClients
let respondToExport

const pageData = (page, { logistics_type, location, page_size = 10 } = {}) => {
    const filteredRows = serverRows.filter((row) =>
        (!logistics_type || String(row.logistics_type) === logistics_type) &&
        (!location || row.location === location)
    )
    return {
        count: filteredRows.length,
        results: filteredRows.slice((page - 1) * page_size, page * page_size),
    }
}
const visibleIds = () => [...container.querySelectorAll('tbody tr')]
    .map((row) => Number(row.querySelector('td')?.textContent))
const selectedPage = () => Number(container.querySelector('[aria-label^="Страница "]')?.getAttribute('aria-label').split(' ')[1])
const pageCalls = () => vi.mocked(api.get).mock.calls
    .filter(([url]) => url === LIST_URL)
    .map(([, config]) => Number(config.params.page || 1))
const button = (label, scope = container) => {
    const labeled = scope.querySelector(`[aria-label="${label}"]`)
    return labeled?.matches('button') ? labeled : labeled?.querySelector('button') ?? null
}
const dialog = () => document.querySelector('[role="dialog"]')

// Avoid nested async act() polling: it can leave React 19 and React Query
// updates overlapping, leading to cascading failures after the first timeout.
const eventually = async (assertion) => {
    await vi.waitFor(assertion, { timeout: 4000, interval: 25 })
}

const click = async (element) => {
    expect(element).not.toBeNull()
    await act(async () => element.click())
}
function LocationProbe() {
    return <output data-testid="location">{useLocation().pathname}</output>
}

const renderList = async (count = 11, { rebillable = false, rows, theme } = {}) => {
    const makeRequest = rebillable ? rebillableRequest : request
    serverRows = rows ?? Array.from({ length: count }, (_, index) => makeRequest(index + 1))
    const list = (
        <QueryClientProvider client={client}>
            <MemoryRouter>
                <RepairRequestListPage />
                <LocationProbe />
            </MemoryRouter>
        </QueryClientProvider>
    )
    await act(async () => root.render(theme ? <ThemeProvider theme={theme}>{list}</ThemeProvider> : list))
    await eventually(() => expect(visibleIds()).toEqual(serverRows.slice(0, 10).map((row) => row.id)))
}
const goToSecondPage = async () => {
    await click(button('Следующая страница'))
    await eventually(() => {
        expect(selectedPage()).toBe(2)
        expect(visibleIds()).toEqual(serverRows.slice(10, 20).map((row) => row.id))
    })
}
const openDelete = async (id = 11) => {
    const row = [...container.querySelectorAll('tbody tr')]
        .find((element) => Number(element.querySelector('td')?.textContent) === id)
    expect(row).toBeDefined()
    await click(button('Удалить', row))
    expect(dialog()?.textContent).toContain(`Заявка №${id}`)
}
const confirmDelete = async () => {
    const confirm = [...dialog().querySelectorAll('button')].find((element) => element.textContent === 'Удалить')
    await click(confirm)
}
const refreshVisibleList = async () => {
    await act(async () => {
        await client.invalidateQueries({ queryKey: repairRequestsKeys.lists(), refetchType: 'active' })
    })
}

beforeEach(() => {
    // Let async act flush query notifications before a test action completes.
    notifyManager.setScheduler(queueMicrotask)
    // jsdom has no layout. Give the dropdown anchors a measurable rectangle.
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 200, 40))
    vi.mocked(api.get).mockReset()
    vi.mocked(api.delete).mockReset()
    vi.mocked(api.post).mockReset()
    vi.mocked(saveAs).mockReset()
    vi.mocked(exportRequestsToExcel).mockReset()
    vi.mocked(useAuth).mockReturnValue({ hasPermission: (permission) => journalPermissions.has(permission) })
    globalThis.Blob = NodeBlob
    localStorage.clear()
    client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    respondToList = pageData
    respondToExport = () => []
    respondToDetail = () => ({
        ...rebillableRequest(1), agreement_number: null, agreement_date: null,
        agreement_claimant: null, agreement_claimant_name: null,
    })
    respondToClients = () => [
        { id: 12, name: 'Активный клиент', isActive: true },
        { id: 13, name: 'Другой активный клиент', isActive: true, has_agreement_seal: true },
        { id: 40, name: 'Чужой архивный клиент', isActive: false },
    ]
    vi.mocked(api.get).mockImplementation(async (url, config) => {
        if (url === repairRequestsApiPaths.export()) return { data: await respondToExport() }
        if (url === LIST_URL) return { data: await respondToList(Number(config.params.page || 1), config.params) }
        if (url === '/api/repair/companies/') return { data: [
            { id: 10, name: 'ООО Ремсервис' },
            { id: 11, name: 'Другая компания' },
        ] }
        if (url === repairRequestsApiPaths.detail(1)) return { data: await respondToDetail() }
        if (url === clientApiPaths.listCreate()) return { data: await respondToClients() }
        throw new Error(`Unexpected GET ${url}`)
    })
    vi.mocked(api.delete).mockImplementation(async (url) => {
        const id = Number(url.match(/\/(\d+)\/$/)[1])
        serverRows = serverRows.filter((row) => row.id !== id)
        return { data: null }
    })
})

afterEach(async () => {
    vi.useRealTimers()
    await act(async () => root.unmount())
    client.clear()
    notifyManager.setScheduler(defaultScheduler)
    vi.restoreAllMocks()
    globalThis.Blob = browserBlob
    container.remove()
    localStorage.clear()
})

describe('repair request deletion on a paginated list', () => {
    it('moves from a sole final row to the previous page without fetching the deleted page again', async () => {
        // This scenario never opens the filters or shows row tooltips.
        localStorage.setItem('row_tooltips_enabled:repairs', 'false')
        await renderList(11, { theme: deferredFilterTheme })
        await goToSecondPage()
        const containingKey = repairRequestsKeys.list({ status: 'closed', page: 4 })
        const unrelatedKey = repairRequestsKeys.list({ status: 'open', page: 3 })
        client.setQueryData(containingKey, { count: 32, results: [request(11), request(99)] })
        client.setQueryData(unrelatedKey, { count: 24, results: [request(98)] })
        client.setQueryData(repairRequestsKeys.detail(11), request(11))
        const callsBefore = pageCalls().length

        await openDelete()
        await confirmDelete()

        // The confirmation's async act flushes the immediate API mocks and query notifications.
        expect(selectedPage()).toBe(1)
        expect(visibleIds()).toEqual(Array.from({ length: 10 }, (_, index) => index + 1))
        expect(pageCalls().slice(callsBefore)).toEqual([1])
        expect(api.delete).toHaveBeenCalledExactlyOnceWith(repairRequestsApiPaths.detail(11))
        expect(client.getQueryData(containingKey)).toEqual({ count: 31, results: [request(99)] })
        expect(client.getQueryData(unrelatedKey)).toEqual({ count: 24, results: [request(98)] })
        expect(client.getQueryData(repairRequestsKeys.detail(11))).toBeUndefined()
        for (const [, data] of client.getQueriesData({ queryKey: repairRequestsKeys.lists() })) {
            expect(data.results.some((row) => row.id === 11)).toBe(false)
        }
    })

    it('stays on the last page and refreshes it when another row remains', async () => {
        await renderList(12)
        await goToSecondPage()
        const callsBefore = pageCalls().length

        await openDelete()
        await confirmDelete()

        await eventually(() => {
            expect(selectedPage()).toBe(2)
            expect(visibleIds()).toEqual([12])
            expect(pageCalls().slice(callsBefore)).toEqual([2])
        })
        const activePage = client.getQueriesData({ queryKey: repairRequestsKeys.lists() })
            .find(([key]) => key[2].page === 2)[1]
        expect(activePage.count).toBe(11)
        expect(activePage.results).toEqual([request(12)])
    })

    it('keeps the current page, cached row and confirmation dialog when deletion fails', async () => {
        await renderList(11)
        await goToSecondPage()
        vi.mocked(api.delete).mockRejectedValueOnce(apiError(500, 'Не удалось удалить заявку'))
        const callsBefore = pageCalls().length

        await openDelete()
        await confirmDelete()

        await eventually(() => expect(document.querySelector('[role="alert"]')?.textContent).toContain('Не удалось'))
        // Let a mistakenly closed MUI dialog finish its exit transition.
        await act(async () => new Promise((resolve) => setTimeout(resolve, 300)))
        expect(selectedPage()).toBe(2)
        expect(visibleIds()).toEqual([11])
        expect(dialog()?.textContent).toContain('Заявка №11')
        expect(pageCalls()).toHaveLength(callsBefore)
        const activePage = client.getQueriesData({ queryKey: repairRequestsKeys.lists() })
            .find(([key]) => key[2].page === 2)[1]
        expect(activePage).toEqual({ count: 11, results: [request(11)] })
    })

    it('prevents page and applied-filter changes while deletion is pending', async () => {
        const pending = deferred()
        await renderList(11)
        await goToSecondPage()
        vi.mocked(api.delete).mockImplementationOnce(async () => {
            await pending.promise
            serverRows = serverRows.filter((row) => row.id !== 11)
            return { data: null }
        })
        await openDelete()
        await confirmDelete()
        const callsBefore = pageCalls().length

        await eventually(() => expect(button('Предыдущая страница').disabled).toBe(true))
        await click(button('Предыдущая страница'))
        await click(button('Сбросить'))
        await click(button('Применить'))
        expect(selectedPage()).toBe(2)
        expect(pageCalls()).toHaveLength(callsBefore)
        expect(dialog()).not.toBeNull()

        await act(async () => pending.resolve())
        await eventually(() => expect(selectedPage()).toBe(1))
    })

    it('discards an older in-flight page response after a successful deletion', async () => {
        await renderList(11)
        await goToSecondPage()
        const oldResponse = deferred()
        const oldPage = pageData(2)
        respondToList = (page) => page === 2 ? oldResponse.promise : pageData(page)
        let refresh
        await act(async () => {
            refresh = client.refetchQueries({ queryKey: repairRequestsKeys.lists(), type: 'active' })
        })
        await openDelete()
        await confirmDelete()
        await eventually(() => expect(selectedPage()).toBe(1))

        await act(async () => {
            oldResponse.resolve(oldPage)
            await refresh
        })

        expect(visibleIds()).not.toContain(11)
        for (const [, data] of client.getQueriesData({ queryKey: repairRequestsKeys.lists() })) {
            expect(data.results.some((row) => row.id === 11)).toBe(false)
        }
    })
})

describe('repair request pagination after concurrent changes', () => {
    it.each([
        ['localized detail', apiError(404, 'Неправильная страница')],
        ['standard DRF detail', apiError(404, 'Invalid page.', false)],
    ])('recovers from an out-of-range page with %s', async (_label, error) => {
        await renderList(11)
        await goToSecondPage()
        serverRows = serverRows.slice(0, 10)
        respondToList = (page) => {
            if (page === 2) throw error
            return pageData(page)
        }

        await refreshVisibleList()

        await eventually(() => {
            expect(selectedPage()).toBe(1)
            expect(visibleIds()).toEqual(Array.from({ length: 10 }, (_, index) => index + 1))
        })
        expect(api.delete).not.toHaveBeenCalled()
    })

    it('clamps the current page when a successful empty response supplies a reduced count', async () => {
        await renderList(11)
        await goToSecondPage()
        serverRows = serverRows.slice(0, 6)

        await refreshVisibleList()

        await eventually(() => {
            expect(selectedPage()).toBe(1)
            expect(visibleIds()).toEqual([1, 2, 3, 4, 5, 6])
        })
        expect(pageCalls().slice(-2)).toEqual([2, 1])
    })

    it.each([
        ['a missing resource', apiError(404, 'Not found.')],
        ['a network failure', new Error('Network unavailable')],
    ])('does not mistake %s for an invalid page', async (_label, error) => {
        await renderList(11)
        await goToSecondPage()
        const callsBefore = pageCalls().length
        respondToList = () => { throw error }

        await refreshVisibleList()

        await eventually(() => {
            expect(container.querySelector('[role="alert"]')).not.toBeNull()
            expect(visibleIds()).toEqual([])
            expect(selectedPage()).toBe(2)
            expect(pageCalls().slice(callsBefore)).toEqual([2])
        })
        expect(api.delete).not.toHaveBeenCalled()
    })
})


const enablePrinting = () => {
    vi.mocked(useAuth).mockReturnValue({
        hasPermission: (permission) => journalPermissions.has(permission) || permission === PERMISSIONS.repairRequests.printClaim,
    })
}
const dateInput = () => dialog()?.querySelector('input[type="date"]')
const claimantInput = () => dialog()?.querySelector('input[role="combobox"]')
const dialogButton = (text) => [...(dialog()?.querySelectorAll('button') ?? [])]
    .find((element) => element.textContent === text)
const openPrint = () => click(button('Печать соглашения'))
const waitForClaimants = () => eventually(() => {
    expect(claimantInput()).not.toBeNull()
    expect(claimantInput().disabled).toBe(false)
})
const openClaimants = () => act(async () => {
    claimantInput().dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
})
const pickClaimant = async (name) => {
    await openClaimants()
    const option = [...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === name)
    await click(option)
}
const changeAgreementDate = (value) => act(async () => {
    const input = dateInput()
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
})
const pdfResponse = () => ({
    data: new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
    headers: {
        'content-type': 'application/pdf',
        'content-disposition': 'attachment; filename="repair-agreement-21.pdf"',
    },
})
const chooseFilter = async (id, name) => {
    const select = container.querySelector(`#${id}[role="combobox"]`)
    expect(select).not.toBeNull()
    await act(async () => select.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
    const option = [...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === name)
    await click(option)
}
const openFilters = () => click(
    [...container.querySelectorAll('button')].find((element) => element.textContent === 'Фильтры'),
)

describe('repair executors and applied filters', () => {
    const companyInput = () => [...container.querySelectorAll('.MuiAutocomplete-root')]
        .find((field) => field.querySelector('label')?.textContent === 'Ремонтирующая компания')
        .querySelector('input[role="combobox"]')
    const chooseCompany = async (name) => {
        await act(async () => {
            companyInput().focus()
            companyInput().dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
        })
        await click([...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === name))
    }
    const expanded = () => container.querySelector('[aria-controls="repair-filters"]').getAttribute('aria-expanded')
    const executor = () => [...container.querySelectorAll('p')]
        .find((element) => element.textContent === 'Исполнитель:')?.nextElementSibling.textContent

    it('formats opening and closing dates independently of status', async () => {
        await renderList(3, { rows: [
            { ...request(1), closing_date: '2026-12-03', request_number: '001-А/7' },
            { ...request(2), status: 'closed', closing_date: null, request_number: null },
            request(3),
        ] })
        const rows = [...container.querySelectorAll('tbody tr')]
        expect(rows.map((row) => row.cells[1].textContent)).toEqual(['16.11.26', '16.11.26', '16.11.26'])
        expect(rows.map((row) => row.cells[2].textContent)).toEqual(['03.12.26', '—', '—'])
        expect(rows.map((row) => row.cells[3].textContent)).toEqual(['001-А/7', '—', '—'])
    })

    it('shows the executor after the object and navigates from its cell', async () => {
        await renderList(2, { rows: [request(1), { ...request(2), repair_company_name: null }] })
        expect([...container.querySelectorAll('thead th')].map((cell) => cell.textContent)).toEqual([
            '№', 'Открыта', 'Закрыта', 'З/Н №', 'Контрагент', 'Объект', 'Исполнитель', 'Статус', 'Вид заявки',
            'Сумма', 'Перевыставлено', 'Действия',
        ])
        const cells = container.querySelectorAll('tbody td:nth-child(7)')
        expect([...cells].map((cell) => cell.textContent)).toEqual(['ООО Ремсервис', '—'])
        await click(cells[0])
        expect(container.querySelector('output').textContent).toBe('/repair/requests/1')
    })

    it('applies the executor once, resets pagination and keeps drafts out of the summary', async () => {
        await renderList()
        await goToSecondPage()
        expect(expanded()).toBe('false')
        expect(executor()).toBeUndefined()
        await openFilters()
        await chooseCompany('ООО Ремсервис')
        expect(expanded()).toBe('true')
        expect(executor()).toBeUndefined()
        await click(button('Применить'))
        expect(expanded()).toBe('false')
        expect(executor()).toBe('ООО Ремсервис')
        const summary = container.querySelector('[aria-controls="repair-filters"]').parentElement
        expect([...summary.querySelectorAll('p')].map((p) => p.textContent).filter((text) => text.endsWith(':')))
            .toEqual(['Период:', 'Исполнитель:'])
        expect(pageCalls()).toEqual([1, 2, 1])
        expect(api.get).toHaveBeenLastCalledWith(LIST_URL, {
            params: expect.objectContaining({ page: 1, repair_company_id: 10 }),
            signal: expect.any(AbortSignal),
        })

        await openFilters()
        expect(companyInput().value).toBe('ООО Ремсервис')
        await chooseCompany('Другая компания')
        expect(executor()).toBe('ООО Ремсервис')
        await refreshVisibleList()
        expect(expanded()).toBe('true')
        expect(executor()).toBe('ООО Ремсервис')
        await openFilters()
        expect(expanded()).toBe('false')
        expect(executor()).toBe('ООО Ремсервис')
        await openFilters()
        await click(button('Сбросить'))
        expect(expanded()).toBe('true')
        expect(executor()).toBeUndefined()
        expect(companyInput().value).toBe('')
    })

    it('restores the applied company name and keeps invalid submissions open', async () => {
        localStorage.setItem('repair_requests_filters', JSON.stringify({ repairCompanyId: 10 }))
        await renderList(1)
        expect(executor()).toBe('ООО Ремсервис')
        await openFilters()
        expect(companyInput().value).toBe('ООО Ремсервис')
        await chooseCompany('Другая компания')
        // jsdom cannot simulate an incompletely typed native date.
        container.querySelector('#repair-date-from').setCustomValidity('Некорректная дата')
        await click(button('Применить'))
        expect(expanded()).toBe('true')
        expect(executor()).toBe('ООО Ремсервис')
        expect(pageCalls()).toEqual([1])
    })
})

describe('repair request operations in the journal and export', () => {
    it('corrects a reversed date range before requesting repairs', async () => {
        vi.useFakeTimers({ toFake: ['Date'] })
        vi.setSystemTime(new Date(2026, 10, 19, 12))
        localStorage.setItem('repair_requests_filters', JSON.stringify({
            dateFrom: '2026-11-01',
            dateTo: '2026-11-16',
        }))
        await renderList(1)
        await openFilters()

        const from = container.querySelector('#repair-date-from')
        await act(async () => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(from, '2026-11-20')
            from.dispatchEvent(new Event('input', { bubbles: true }))
        })
        expect(from.value).toBe('2026-11-20')
        await act(async () => from.dispatchEvent(new FocusEvent('focusout', { bubbles: true })))
        expect(from.value).toBe('2026-11-19')

        await click(button('Применить'))
        await eventually(() => expect(api.get).toHaveBeenLastCalledWith(LIST_URL, {
            params: expect.objectContaining({ date_from: '2026-11-19', date_to: '2026-11-19' }),
            signal: expect.any(AbortSignal),
        }))
    })

    it.each([
        ['Удалить', (row) => button('Удалить', row)],
        ['Address', (row) => [...row.cells].find((cell) => cell.textContent === 'Object 1')],
    ])('displays grouped totals and gives the %s tooltip priority over the description', async (tooltipText, target) => {
        await renderList(2, {
            rows: [
                { ...request(1), request_sum: '20000.00', rebillable_sum: '15046.40', description: 'Замена шланга' },
                { ...request(2), rebillable_sum: '0.00', description: ' ' },
            ],
        })

        const headers = [...container.querySelectorAll('thead th')].map((cell) => cell.textContent)
        const rows = [...container.querySelectorAll('tbody tr')]
        expect(rows.map((row) => row.cells[headers.indexOf('Сумма')].textContent)).toEqual([
            '20 000.00 руб.', '100.00 руб.',
        ])
        expect(rows.map((row) => row.cells[headers.indexOf('Перевыставлено')].textContent)).toEqual([
            '15 046.40 руб.', '0.00 руб.',
        ])
        const [describedRow, blankRow] = rows
        const tooltips = () => [...document.querySelectorAll('[role="tooltip"]')].map((tooltip) => tooltip.textContent)
        const hover = async (element, delay = 0) => {
            await act(async () => {
                element.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))
            })
            // Let the hover update commit before advancing the tooltip transition.
            if (delay) await act(async () => vi.advanceTimersByTimeAsync(delay))
        }

        vi.useFakeTimers()
        try {
            await hover(blankRow, 250)
            expect(tooltips()).toEqual([])

            await hover(describedRow, 249)
            expect(tooltips()).toEqual([])
            await act(async () => vi.advanceTimersByTimeAsync(1))
            expect(tooltips()).toEqual(['Замена шланга'])

            await hover(target(describedRow), tooltipText === 'Удалить' ? 100 : 0)
            expect(tooltips()).toEqual([tooltipText])

            if (tooltipText === 'Address') {
                await hover(describedRow.cells[0])
                expect(tooltips()).toEqual(['Замена шланга'])
            }
        } finally {
            vi.useRealTimers()
        }
    })

    it('shows a closing-files menu at the right of rows and opens files through the API', async () => {
        enablePrinting()
        const files = [
            { id: 21, file_name: 'Акт', file: '/media/closing/act.pdf' },
            { id: 22, file_name: '', file: '/media/closing/photo.jpg' },
            { id: 23, file_name: 'Недоступный файл', file: null },
        ]
        await renderList(4, {
            rows: [
                { ...rebillableRequest(1), closing_files: files },
                { ...request(2), closing_files: [] },
                { ...request(3), closing_files: [files[2]] },
                request(4),
            ],
        })
        const [withFiles, empty, unavailable, missing] = container.querySelectorAll('tbody tr')
        const closingFilesButton = (row) => button('Файлы закрытия', row)
        const view = closingFilesButton(withFiles)
        const headers = [...container.querySelectorAll('th')].map((cell) => cell.textContent)
        const actions = withFiles.cells[headers.indexOf('Действия')]
        expect(view?.getAttribute('aria-label')).toBe('Файлы закрытия')
        expect(view?.getAttribute('aria-haspopup')).toBe('menu')
        expect(view.querySelector('[data-testid="MoreVertIcon"]')).not.toBeNull()
        expect(view.textContent.trim()).toBe('')
        expect([...actions.querySelectorAll('button')]).toEqual([
            button('Печать соглашения', withFiles),
            button('Удалить', withFiles),
            view,
        ])
        expect(closingFilesButton(empty)).toBeNull()
        expect(closingFilesButton(unavailable)).toBeNull()
        expect(closingFilesButton(missing)).toBeNull()

        vi.useFakeTimers()
        try {
            await act(async () => view.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
            await act(async () => vi.advanceTimersByTimeAsync(250))
            expect(document.querySelector('[role="tooltip"]')?.textContent).toBe('Файлы закрытия')
            expect(document.querySelector('[role="menu"]')).toBeNull()

            await click(view)
            const menu = document.querySelector('[role="menu"]')
            expect(menu).not.toBeNull()
            expect(view.getAttribute('aria-expanded')).toBe('true')

            const actions = [...menu.querySelectorAll('[role="menuitem"]')]
            expect(actions.map((action) => action.textContent)).toEqual(['Акт', 'Файл 22'])
            expect(menu.querySelector('a[href]')).toBeNull()

            vi.spyOn(window, 'open').mockReturnValue(null)
            vi.mocked(api.get).mockResolvedValueOnce({
                data: new Blob(['legacy document'], { type: 'application/octet-stream' }),
                headers: { 'content-disposition': 'attachment; filename="legacy.doc"' },
            })
            await click(actions[0])
            await act(async () => vi.runOnlyPendingTimersAsync())
            expect(document.querySelector('[role="menu"]')).toBeNull()
            expect(view.getAttribute('aria-expanded')).not.toBe('true')
            expect(container.querySelector('[data-testid="location"]').textContent).toBe('/')
            expect(api.get).not.toHaveBeenCalledWith(repairRequestsApiPaths.detail(1))
            expect(api.get).toHaveBeenLastCalledWith('/api/repair/requests/1/closing_files/21/content/', {
                responseType: 'blob',
            })
            expect(saveAs).toHaveBeenCalledExactlyOnceWith(expect.any(Blob), 'legacy.doc')
        } finally {
            vi.useRealTimers()
        }
    })

    it.each([
        ['4500.00', '2283.00', '6783.00', '4 500,00', '2 283,00'],
        ['1500.00', '0.00', '1500.00', '1 500,00', '0,00'],
        ['0.00', '2750.00', '2750.00', '0,00', '2 750,00'],
        ['0.00', '0.00', '0.00', '0,00', '0,00'],
    ])('shows two expense lines for parts %s and services %s without fetching details', async (
        parts, services, total, partsText, servicesText,
    ) => {
        await renderList(1, { rows: [{
            ...request(1), parts_sum: parts, services_sum: services,
            request_sum: total, rebillable_sum: '999.99',
        }] })
        const calls = api.get.mock.calls.length
        const headers = [...container.querySelectorAll('thead th')].map((cell) => cell.textContent)
        const amount = container.querySelector('tbody tr').cells[headers.indexOf('Сумма')]
        await act(async () => amount.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
        const tooltip = document.querySelector('[role="tooltip"] .MuiTooltip-tooltip')
        expect([...tooltip.children].map((line) => line.textContent)).toEqual([
            'Запчасти: ' + partsText + ' руб.', 'Услуги: ' + servicesText + ' руб.',
        ])
        expect(api.get).toHaveBeenCalledTimes(calls)
        await click(amount)
        expect(container.querySelector('output').textContent).toBe('/repair/requests/1')
    })

    it('opens the object tooltip immediately on a row without a description', async () => {
        await renderList(1)
        const row = container.querySelector('tbody tr')
        const object = [...row.cells].find((cell) => cell.textContent === 'Object 1')

        vi.useFakeTimers()
        try {
            await act(async () => object.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
            expect(document.querySelector('[role="tooltip"]')?.textContent).toBe('Address')
        } finally {
            vi.useRealTimers()
        }
    })

    it('can hide and restore row and object tooltips and remembers the switch after reopening', async () => {
        const additionalServicesPreference = 'row_tooltips_enabled:additional_services'
        localStorage.setItem(additionalServicesPreference, 'true')
        const rows = [{ ...request(1), description: 'Замена шланга' }]
        await renderList(1, { rows })
        const toggle = () => container.querySelector('input[role="switch"]')
        const hover = (selector) => act(async () => {
            container.querySelector(selector).dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))
        })
        const tooltip = () => document.querySelector('[role="tooltip"]')

        expect(toggle().checked).toBe(true)
        expect(toggle().closest('label').nextElementSibling.contains(button('Экспорт в Excel'))).toBe(true)
        await hover('[data-row-tooltip-object]')
        expect(tooltip()?.textContent).toBe('Address')

        await click(toggle())
        expect(toggle().checked).toBe(false)
        expect(localStorage.getItem(additionalServicesPreference)).toBe('true')
        await hover('[data-row-tooltip-object]')
        await hover('[data-row-tooltip-amount]')
        expect(tooltip()).toBeNull()
        await hover('tbody td')
        await act(async () => new Promise((resolve) => setTimeout(resolve, 250)))
        expect(tooltip()).toBeNull()

        await act(async () => root.render(null))
        await renderList(1, { rows })
        expect(toggle().checked).toBe(false)

        await click(toggle())
        expect(toggle().checked).toBe(true)
        expect(tooltip()).toBeNull()
        await hover('[data-row-tooltip-object]')
        expect(tooltip()?.textContent).toBe('Address')
    })

    it('labels every scenario and shows printing for repairs and logistics with positive reimbursement', async () => {
        enablePrinting()
        await renderList(scenarios.length, { rows: scenarios })

        const rows = [...container.querySelectorAll('tbody tr')]
        expect(rows.map((row) => row.cells[8].textContent)).toEqual([
            'Доставка', 'Вывоз', 'Ремонт на объекте', 'Ремонт в мастерской', 'Замена',
        ])
        expect(rows.map((row) => button('Печать соглашения', row)?.disabled)).toEqual([
            false, false, false, false, false,
        ])
        expect(dialog()).toBeNull()
        expect(api.post).not.toHaveBeenCalled()
    })

    it.each(['delivery', 'pickup', 'replacement'])('downloads an agreement for a rebillable %s row', async (logisticsType) => {
        enablePrinting()
        const row = { ...rebillableRequest(1), logistics_type: logisticsType }
        respondToDetail = () => row
        const response = pdfResponse()
        vi.mocked(api.post).mockResolvedValueOnce(response)
        await renderList(1, { rows: [row] })
        await openPrint()
        await waitForClaimants()
        await pickClaimant('Активный клиент')
        await click(dialogButton('Скачать PDF'))
        await eventually(() => expect(saveAs).toHaveBeenCalledExactlyOnceWith(response.data, 'repair-agreement-21.pdf'))
        expect(api.get).toHaveBeenCalledWith(repairRequestsApiPaths.detail(1))
        expect(api.post).toHaveBeenCalledExactlyOnceWith(
            repairRequestsApiPaths.agreement(1),
            { agreement_date: expect.any(String), agreement_claimant: 12, with_seal: false },
            expect.any(Object),
        )
    })

    it('filters by every operation, combines the regular repair filter with location, and resets', async () => {
        await renderList(scenarios.length, { rows: scenarios })

        for (const [label, value, ids] of [
            ['Доставка', 'delivery', [1]],
            ['Вывоз', 'pickup', [2]],
            ['Замена', 'replacement', [5]],
            ['Обычный ремонт', 'null', [3, 4]],
        ]) {
            await openFilters()
            await chooseFilter('repair-logistics', label)
            await click(button('Применить'))
            await eventually(() => expect(visibleIds()).toEqual(ids))
            expect(api.get).toHaveBeenLastCalledWith(LIST_URL, {
                params: expect.objectContaining({ page: 1, logistics_type: value }),
                signal: expect.any(AbortSignal),
            })
        }

        await openFilters()
        await chooseFilter('repair-location', 'В мастерской')
        await click(button('Применить'))
        await eventually(() => expect(visibleIds()).toEqual([4]))
        expect(api.get).toHaveBeenLastCalledWith(LIST_URL, {
            params: expect.objectContaining({ location: 'workshop', logistics_type: 'null' }),
            signal: expect.any(AbortSignal),
        })

        await click(button('Сбросить'))
        await eventually(() => expect(visibleIds()).toEqual([1, 2, 3, 4, 5]))
        expect(JSON.parse(localStorage.getItem('repair_requests_filters'))).toMatchObject({
            dateFrom: container.querySelector('#repair-date-from').value,
            dateTo: container.querySelector('#repair-date-to').value,
            logisticsType: '',
            location: '',
        })
        expect(container.querySelector('#repair-logistics').parentElement.querySelector('input').value).toBe('')
    })

    it('exports the applied filter snapshot with the selected logistics value and no pagination', async () => {
        const replacement = scenarios.find((row) => row.logistics_type === 'replacement')
        const exportRows = [{
            id: replacement.id,
            request_date: replacement.request_date,
            status: replacement.status,
            location: replacement.location,
            logistics_type: replacement.logistics_type,
            customer: replacement.construction_object.customer_name,
            construction_object: replacement.construction_object.name,
            repair_company: 'ООО Сервис',
            request_sum: replacement.request_sum,
            rebillable_sum: '25.00',
        }]
        respondToExport = () => exportRows
        await renderList(scenarios.length, { rows: scenarios })
        await openFilters()
        await chooseFilter('repair-logistics', 'Замена')
        await click(button('Применить'))
        await eventually(() => expect(visibleIds()).toEqual([5]))
        await openFilters()
        await chooseFilter('repair-logistics', 'Доставка')
        await click(button('Экспорт в Excel'))

        await eventually(() => {
            expect(api.get).toHaveBeenLastCalledWith(repairRequestsApiPaths.export(), {
                params: { date_from: expect.any(String), date_to: expect.any(String), logistics_type: 'replacement' },
            })
            expect(exportRequestsToExcel).toHaveBeenCalledExactlyOnceWith(
                exportRows,
                expect.objectContaining({ logisticsType: 'replacement' }),
            )
        })
    })

    it('hides export, add, and delete if the viewer lacks those permissions', async () => {
        vi.mocked(useAuth).mockReturnValue({
            hasPermission: (permission) => permission === PERMISSIONS.repairRequests.view,
        })
        await renderList(1)
        expect(button('Экспорт в Excel')).toBeNull()
        expect(button('Добавить')).toBeNull()
        expect(button('Удалить')).toBeNull()
    })

    it('sends the existing filters alongside regular repair and keys exports by operation', async () => {
        const filters = {
            dateFrom: '2026-11-01',
            dateTo: '2026-11-10',
            status: 'closed',
            location: 'workshop',
            logisticsType: 'null',
            repairCompanyId: 10,
            customerId: 7,
            objectId: 8,
            page: 2,
            pageSize: 5,
        }
        const filterParams = {
            date_from: '2026-11-01',
            date_to: '2026-11-10',
            status: 'closed',
            location: 'workshop',
            logistics_type: 'null',
            repair_company_id: 10,
            customer_id: 7,
            object_id: 8,
        }
        respondToList = () => ({ count: 0, results: [] })
        await fetchRepairRequests(filters)
        expect(api.get).toHaveBeenLastCalledWith(LIST_URL, {
            params: { ...filterParams, page: 2, page_size: 5 },
        })
        await fetchExportRequests(filters)
        expect(api.get).toHaveBeenLastCalledWith(repairRequestsApiPaths.export(), { params: filterParams })
        expect(repairRequestsKeys.requests_export(filters)).not.toEqual(
            repairRequestsKeys.requests_export({ ...filters, logisticsType: '' }),
        )
    })
})

const savedAgreement = (claimant = 12, name = 'Активный клиент') => ({
    ...rebillableRequest(1),
    agreement_number: 21,
    agreement_date: '2026-12-02',
    agreement_claimant: claimant,
    agreement_claimant_name: name,
})

describe('repair agreement printing from the request list', () => {
    it('hides printing without permission even when the repair is rebillable', async () => {
        await renderList(1, { rebillable: true })
        expect(button('Печать соглашения')).toBeNull()
    })

    it('disables printing for a repair with no rebillable items', async () => {
        enablePrinting()
        await renderList(1)
        expect(button('Печать соглашения').disabled).toBe(true)
        await click(button('Печать соглашения'))
        expect(api.get).not.toHaveBeenCalledWith(repairRequestsApiPaths.detail(1))
        expect(dialog()).toBeNull()
    })

    it.each(['delivery', 'pickup', 'replacement'])('disables printing for %s with zero reimbursement', async (logisticsType) => {
        enablePrinting()
        await renderList(1, { rows: [{ ...request(1), logistics_type: logisticsType, has_rebillable_items: true }] })
        expect(button('Печать соглашения').disabled).toBe(true)
        expect(container.textContent).toContain('0.00 руб.')
        expect(dialog()).toBeNull()
    })

    it.each(['delivery', 'pickup', 'replacement'])('opens the agreement if the fresh detail is now %s', async (logisticsType) => {
        enablePrinting()
        respondToDetail = () => ({ ...rebillableRequest(1), logistics_type: logisticsType })
        await renderList(1, { rebillable: true })
        await openPrint()
        await eventually(() => expect(dialog()).not.toBeNull())
        expect(api.get).toHaveBeenCalledWith(repairRequestsApiPaths.detail(1))
        expect(api.post).not.toHaveBeenCalled()
    })

    it('explains why printing is unavailable and refreshes the list when detail has zero reimbursement', async () => {
        enablePrinting()
        respondToDetail = () => ({ ...rebillableRequest(1), rebillable_sum: '0.00' })
        await renderList(1, { rebillable: true })
        serverRows = [request(1)]
        await openPrint()
        await eventually(() => {
            expect(document.querySelector('[role="alert"]')?.textContent).toContain('Сумма возмещения должна быть больше нуля.')
            expect(button('Печать соглашения').disabled).toBe(true)
        })
        expect(dialog()).toBeNull()
        expect(api.post).not.toHaveBeenCalled()
    })

    it('keeps printing locked until Excel export finishes', async () => {
        enablePrinting()
        const pending = deferred()
        respondToExport = () => pending.promise
        await renderList(1, { rebillable: true })

        await click(button('Экспорт в Excel'))
        expect(button('Печать соглашения').disabled).toBe(true)
        await click(button('Печать соглашения'))
        expect(api.get).not.toHaveBeenCalledWith(repairRequestsApiPaths.detail(1))
        expect(dialog()).toBeNull()

        await act(async () => pending.resolve([]))
        await eventually(() => expect(button('Печать соглашения').disabled).toBe(false))
    })

    it('fetches current detail before first print without navigating the row', async () => {
        enablePrinting()
        const detail = deferred()
        respondToDetail = () => detail.promise
        await renderList(1, { rebillable: true })
        client.setQueryData(repairRequestsKeys.detail(1), savedAgreement())
        await openPrint()
        expect(button('Печать соглашения').disabled).toBe(true)
        expect(dialog()).toBeNull()
        expect(container.querySelector('[data-testid="location"]').textContent).toBe('/')
        expect(api.get).toHaveBeenCalledWith(repairRequestsApiPaths.detail(1))

        await act(async () => detail.resolve(rebillableRequest(1)))
        await waitForClaimants()
        expect(dialog().textContent).toContain('Номер соглашения будет присвоен автоматически')
        expect(dateInput().value).toBe(new Date().toLocaleDateString('en-CA'))
        expect(claimantInput().value).toBe('')
        expect(dialogButton('Скачать PDF').disabled).toBe(true)
        await pickClaimant('Активный клиент')
        expect(claimantInput().value).toBe('Активный клиент')
        expect(dialogButton('Скачать PDF').disabled).toBe(false)
    })

    it('prefills a saved number, date and active claimant', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement()
        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()

        expect(dialog().textContent).toContain('Номер соглашения: № 21')
        expect(dateInput().value).toBe('2026-12-02')
        expect(claimantInput().value).toBe('Активный клиент')
        expect(dialogButton('Скачать PDF').disabled).toBe(false)
    })

    it('allows retaining the saved archived claimant and excludes other archived Clients', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement(99, 'Сохранённый клиент')
        const response = pdfResponse()
        vi.mocked(api.post).mockResolvedValueOnce(response)
        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()

        expect(claimantInput().value).toBe('Сохранённый клиент (архив)')
        await openClaimants()
        expect([...document.querySelectorAll('[role="option"]')].map((item) => item.textContent)).toEqual([
            'Сохранённый клиент (архив)', 'Активный клиент', 'Другой активный клиент',
        ])
        await click([...document.querySelectorAll('[role="option"]')][0])
        await click(dialogButton('Скачать PDF'))
        await eventually(() => expect(saveAs).toHaveBeenCalledOnce())
        expect(api.post).toHaveBeenCalledWith(
            repairRequestsApiPaths.agreement(1),
            { agreement_date: '2026-12-02', agreement_claimant: 99, with_seal: false },
            expect.any(Object),
        )
    })

    it('allows opting out of a saved signer seal and resets on claimant changes', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement(13, 'Другой активный клиент')
        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()
        const seal = () => dialog().querySelector('input[type="checkbox"]')
        expect(seal().checked).toBe(true)
        await click(seal())
        expect(seal().checked).toBe(false)
        await pickClaimant('Активный клиент')
        expect(seal().checked).toBe(false)
        expect(seal().disabled).toBe(true)
        await pickClaimant('Другой активный клиент')
        expect(seal().checked).toBe(true)
    })

    it('downloads one PDF, locks all close paths while pending, then refreshes list and detail', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement()
        const pending = deferred()
        vi.mocked(api.post).mockReturnValueOnce(pending.promise)
        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()
        await changeAgreementDate('2026-12-03')
        await pickClaimant('Другой активный клиент')
        expect(dialog().querySelector('input[type="checkbox"]').checked).toBe(true)
        const callsBefore = pageCalls().length
        const form = dialog().querySelector('form')
        await act(async () => {
            form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
            form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
        })
        await eventually(() => expect(dialogButton('Подготовка PDF...').disabled).toBe(true))
        expect(api.post).toHaveBeenCalledExactlyOnceWith(
            repairRequestsApiPaths.agreement(1),
            { agreement_date: '2026-12-03', agreement_claimant: 13, with_seal: true },
            { responseType: 'blob', headers: { Accept: 'application/pdf' } },
        )
        expect(dialogButton('Отмена').disabled).toBe(true)
        await click(dialogButton('Отмена'))
        await act(async () => {
            dialog().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
            const backdrop = dialog().closest('.MuiDialog-container')
            backdrop.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
            backdrop.click()
        })
        expect(dialog()).not.toBeNull()
        expect(saveAs).not.toHaveBeenCalled()

        respondToDetail = () => ({ ...savedAgreement(13, 'Другой активный клиент'), agreement_date: '2026-12-03' })
        const response = pdfResponse()
        await act(async () => pending.resolve(response))
        await eventually(() => {
            expect(saveAs).toHaveBeenCalledExactlyOnceWith(response.data, 'repair-agreement-21.pdf')
            expect(dialog()).toBeNull()
            expect(client.getQueryState(repairRequestsKeys.detail(1)).isInvalidated).toBe(true)
            expect(pageCalls().slice(callsBefore)).toEqual([1])
        })
        await openPrint()
        await waitForClaimants()
        expect(dateInput().value).toBe('2026-12-03')
        expect(claimantInput().value).toBe('Другой активный клиент')
    })

    it('shows a missing bank account error beside the claimant and keeps inputs for retry', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement()
        const bankAccountError = 'Укажите расчётный счёт выбранного потерпевшего.'
        vi.mocked(api.post).mockRejectedValueOnce({
            response: {
                status: 400,
                data: new Blob([JSON.stringify({
                    errors: { agreement_claimant: bankAccountError },
                    messages: [`Потерпевший: ${bankAccountError}`],
                })], { type: 'application/json' }),
            },
        }).mockResolvedValueOnce(pdfResponse())

        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()
        await changeAgreementDate('2026-12-05')
        await pickClaimant('Другой активный клиент')
        await click(dialogButton('Скачать PDF'))

        await eventually(() => {
            const claimantError = dialog().querySelector('[id$="-claimant-error"]')
            expect(claimantError?.textContent).toBe(bankAccountError)
            expect(claimantError?.getAttribute('role')).toBe('alert')
        })
        expect(dateInput().value).toBe('2026-12-05')
        expect(claimantInput().value).toBe('Другой активный клиент')
        expect(saveAs).not.toHaveBeenCalled()
        expect(dialogButton('Скачать PDF').disabled).toBe(false)

        await click(dialogButton('Скачать PDF'))
        await eventually(() => expect(saveAs).toHaveBeenCalledOnce())
        expect(api.post).toHaveBeenCalledTimes(2)
        expect(api.post.mock.calls[0]).toEqual(api.post.mock.calls[1])
    })

    it.each([
        ['customer', 'Укажите полное наименование и ФИО подписанта ответственного лица.', true],
        ['rental_contract', 'Укажите номер договора аренды.', true],
        ['specifications', 'Сумма возмещения должна быть больше нуля.', true],
        ['construction_object', 'Выберите объект ремонта.', false],
    ])('shows the %s validation message without its field prefix', async (field, message, hasFieldError) => {
        enablePrinting()
        respondToDetail = () => savedAgreement()
        vi.mocked(api.post).mockRejectedValueOnce({
            response: {
                status: 400,
                data: new Blob([JSON.stringify({
                    ...(hasFieldError ? { errors: { [field]: [message] } } : {}),
                    messages: [`${field}: ${message}`],
                })], { type: 'application/json' }),
            },
        })

        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()
        await click(dialogButton('Скачать PDF'))

        await eventually(() => expect(dialog()?.querySelector('[role="alert"]')?.textContent).toBe(message))
        expect(saveAs).not.toHaveBeenCalled()
    })

    it('shows a JSON Blob error and preserves the changed date and claimant for retry', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement()
        const errorMessage = 'Потерпевший: Укажите ФИО подписанта.'
        vi.mocked(api.post).mockRejectedValueOnce({
            response: {
                status: 400,
                data: new Blob([JSON.stringify({ errors: { agreement_claimant: ['Укажите ФИО подписанта.'] }, messages: [errorMessage] })], {
                    type: 'application/json',
                }),
            },
        }).mockResolvedValueOnce(pdfResponse())
        await renderList(1, { rebillable: true })
        await openPrint()
        await waitForClaimants()
        await changeAgreementDate('2026-12-04')
        await pickClaimant('Другой активный клиент')
        await click(dialogButton('Скачать PDF'))

        await eventually(() => {
            const claimantError = dialog().querySelector('[id$="-claimant-error"]')
            expect(claimantError?.textContent).toBe('Укажите ФИО подписанта.')
            expect(claimantError?.getAttribute('role')).toBe('alert')
        })
        expect(dateInput().value).toBe('2026-12-04')
        expect(claimantInput().value).toBe('Другой активный клиент')
        expect(saveAs).not.toHaveBeenCalled()
        expect(dialogButton('Отмена').disabled).toBe(false)
        await click(dialogButton('Скачать PDF'))
        await eventually(() => expect(saveAs).toHaveBeenCalledOnce())
        expect(api.post).toHaveBeenCalledTimes(2)
        expect(api.post.mock.calls[0]).toEqual(api.post.mock.calls[1])
    })

    it('reports an inaccessible Client list and keeps the saved selection visible', async () => {
        enablePrinting()
        respondToDetail = () => savedAgreement()
        respondToClients = () => { throw apiError(403, 'Недостаточно прав для просмотра клиентов.') }
        await renderList(1, { rebillable: true })
        await openPrint()
        await eventually(() => expect(dialog()?.textContent).toContain('Недостаточно прав для просмотра клиентов.'))

        expect(claimantInput().value).toBe('Активный клиент')
        expect(dialogButton('Скачать PDF').disabled).toBe(true)
        expect(api.post).not.toHaveBeenCalled()
    })
})

it('starts at page one after resizing and uses the new size after deleting the last row', async () => {
    await renderList(26)
    expect(container.textContent).toContain('1–10 из 26')
    await goToSecondPage()
    const size = container.querySelector('.MuiTablePagination-root [role="combobox"]')
    await act(async () => size.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
    const options = [...document.querySelectorAll('[role="option"]')]
    expect(options.map((option) => option.textContent)).toEqual(['10', '25', '50'])
    await click(options[1])
    await eventually(() => {
        expect(visibleIds()).toHaveLength(25)
        expect(container.textContent).toContain('1–25 из 26')
    })
    await click(button('Следующая страница'))
    await eventually(() => expect(visibleIds()).toEqual([26]))
    expect(container.textContent).toContain('26–26 из 26')
    await openDelete(26)
    await confirmDelete()
    await eventually(() => expect(container.textContent).toContain('1–25 из 25'))
    expect(pageCalls()).toEqual([1, 2, 1, 2, 1])
    expect(button('Следующая страница').disabled).toBe(true)
})

it('shows the empty range with both navigation buttons disabled', async () => {
    await renderList(0)
    await eventually(() => expect(container.textContent).toContain('0–0 из 0'))
    expect(button('Предыдущая страница').disabled).toBe(true)
    expect(button('Следующая страница').disabled).toBe(true)
})
