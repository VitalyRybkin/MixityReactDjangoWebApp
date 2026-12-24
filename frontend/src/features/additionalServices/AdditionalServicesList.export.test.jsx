import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import api from '../../api.js'
import { AuthContext } from '../../pages/auth/context/useAuth.js'

import AdditionalServicesList from './AdditionalServicesList.jsx'
import { additionalServicePaths } from './utils/additionalServices.api.js'
import { exportAdditionalServicesToExcel } from './utils/exportAdditionalServices.js'

vi.mock('../../api.js', () => ({ default: { get: vi.fn() } }))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('../customers/utils/customers.queries.js', () => ({
    useGetCustomers: () => ({ data: [] }),
    useGetCustomerObjects: () => ({ data: [] }),
    useGetCustomerContracts: () => ({ data: [] }),
}))
vi.mock('./utils/exportAdditionalServices.js', () => ({ exportAdditionalServicesToExcel: vi.fn() }))

const storageKey = 'additional_services_filters'
const listPath = '/additional-services'
const viewPermission = 'additional_services.view_additionalservicerequest'
const exportPermission = 'additional_services.export_additionalservicerequest'
const addPermission = 'additional_services.add_additionalservicerequest'
const deletePermission = 'additional_services.delete_additionalservicerequest'
const listRow = { id: 11, service_date: '2026-11-16', direction: 'delivery', status: 'open' }
const totals = { cost: '10000.00', charge: '15046.40', margin: '5046.40' }
const exportedRows = [{ ...listRow, additional_service_sum: '12.30' }, { id: 12 }]

let client
let container
let root
let fetchExport

function CurrentPath() {
    return <output>{useLocation().pathname}</output>
}

const button = (label) => {
    const labeled = container.querySelector(`[aria-label="${label}"]`)
    return labeled?.matches('button') ? labeled : labeled?.querySelector('button') ?? null
}
const filterButton = () => [...container.querySelectorAll('button')]
    .find((element) => element.textContent.trim() === 'Фильтры')
const selectedPage = () => container.querySelector('[aria-label^="Страница "]')?.getAttribute('aria-label').split(' ')[1]
const downloadButton = () => button('Экспорт в Excel')
const itemNameInput = () => {
    const label = [...container.querySelectorAll('label')]
        .find((element) => element.textContent === 'Наименование услуги')
    return label && document.getElementById(label.htmlFor)
}
const waitForRender = (assertion) => vi.waitFor(async () => {
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
    assertion()
})
const alert = () => document.querySelector('[role="alert"]')
const click = (element) => act(async () => element.click())
const deferred = () => {
    let resolve
    const promise = new Promise((resolvePromise) => {
        resolve = resolvePromise
    })
    return { promise, resolve }
}

const renderList = async (...permissions) => {
    await act(async () => root.render(
        <QueryClientProvider client={client}>
            <MemoryRouter initialEntries={[listPath]}>
                <AuthContext.Provider value={{ hasPermission: (permission) => permissions.includes(permission) }}>
                    <AdditionalServicesList />
                    <CurrentPath />
                </AuthContext.Provider>
            </MemoryRouter>
        </QueryClientProvider>,
    ))
    await waitForRender(() => expect(container.querySelector('tbody td')?.textContent).toBe('11'))
}

beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    fetchExport = vi.fn().mockResolvedValue({ data: exportedRows })
    vi.mocked(exportAdditionalServicesToExcel).mockReset()
    vi.mocked(api.get).mockReset().mockImplementation(async (url, config) => {
        if (url === additionalServicePaths.list) {
            return {
                data: { count: 11, results: [{ ...listRow, totals, object_name: 'Площадка № 2', description: 'Перестановка силоса' }] },
            }
        }
        if (url === additionalServicePaths.export) return fetchExport(config.params)
        if (url === additionalServicePaths.providers) return { data: [] }
        throw new Error(`Unexpected GET ${url}`)
    })
})

afterEach(async () => {
    vi.useRealTimers()
    await act(async () => root.unmount())
    client.clear()
    container.remove()
    localStorage.removeItem(storageKey)
    localStorage.removeItem('row_tooltips_enabled')
    localStorage.removeItem('row_tooltips_enabled:repairs')
    localStorage.removeItem('row_tooltips_enabled:additional_services')
})

it('formats the rebilled total and switches the tooltip between the row and object', async () => {
    await renderList(viewPermission, deletePermission)

    const headers = [...container.querySelectorAll('thead th')].map((header) => header.textContent)
    const rebilledColumn = headers.indexOf('Перевыставлено')
    expect(container.querySelectorAll('tbody td')[rebilledColumn]?.textContent).toBe('15 046.40 руб.')

    const row = container.querySelector('tbody tr')
    const objectCell = row.cells[headers.indexOf('Объект')]
    const deleteButton = button('Удалить')
    const anchorBounds = vi.spyOn(deleteButton.parentElement, 'getBoundingClientRect')
        .mockReturnValue(new DOMRect(300, 10, 40, 40))
    const hover = (target, relatedTarget = null) => act(async () => {
        target.dispatchEvent(new MouseEvent('mouseover', { bubbles: true, clientX: 120, clientY: 24, relatedTarget }))
        target.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 120, clientY: 24 }))
    })
    const advanceTime = (milliseconds) => act(async () => vi.advanceTimersByTimeAsync(milliseconds))
    const tooltips = () => [...document.querySelectorAll('[role="tooltip"]')].map((tooltip) => tooltip.textContent)
    const tooltipBackground = () => getComputedStyle(
        document.querySelector('[role="tooltip"] .MuiTooltip-tooltip'),
    ).backgroundColor
    vi.useFakeTimers()
    try {
        await hover(objectCell)
        expect(tooltips()).toEqual(['Площадка № 2'])

        await act(async () => {
            objectCell.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: container }))
        })
        // Flush the leave timer, then the exit scheduled by that render.
        await advanceTime(1)
        await advanceTime(1)
        expect(tooltips()).toEqual([])

        await hover(row.cells[0])
        await advanceTime(249)
        expect(tooltips()).toEqual([])

        await advanceTime(1)
        expect(tooltips()).toEqual(['Перестановка силоса'])
        const descriptionBackground = tooltipBackground()

        await hover(objectCell, row.cells[0])
        expect(tooltips()).toEqual(['Площадка № 2'])
        expect(tooltipBackground()).not.toBe(descriptionBackground)

        await hover(row.cells[0], objectCell)
        expect(tooltips()).toEqual(['Перестановка силоса'])
        expect(tooltipBackground()).toBe(descriptionBackground)

        await hover(deleteButton, row.cells[0])
        await advanceTime(100)
        expect(tooltips()).toEqual(['Удалить'])
    } finally {
        vi.useRealTimers()
        anchorBounds.mockRestore()
    }
})

it('toggles row tooltips, saves the setting separately from Repairs, and restores it on reopen', async () => {
    localStorage.setItem('row_tooltips_enabled:repairs', 'false')
    await renderList(viewPermission)

    const toggle = container.querySelector('[role="switch"]')
    expect(toggle.labels[0].textContent).toBe('Подсказки')
    expect(toggle.checked).toBe(true)

    const hover = (selector) => act(async () => {
        container.querySelector(selector).dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))
    })
    await hover('tbody [data-row-tooltip-object]')
    expect(document.querySelector('[role="tooltip"]')?.textContent).toBe('Площадка № 2')

    await click(toggle)
    expect(toggle.checked).toBe(false)
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    vi.useFakeTimers()
    try {
        await hover('tbody td')
        await act(async () => vi.advanceTimersByTimeAsync(250))
        expect(document.querySelector('[role="tooltip"]')).toBeNull()
        await hover('tbody [data-row-tooltip-object]')
        expect(document.querySelector('[role="tooltip"]')).toBeNull()
    } finally {
        vi.useRealTimers()
    }

    await act(async () => root.render(null))
    await renderList(viewPermission)
    const reopenedToggle = container.querySelector('[role="switch"]')
    expect(reopenedToggle.checked).toBe(false)
    await hover('tbody [data-row-tooltip-object]')
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    await click(reopenedToggle)
    expect(reopenedToggle.checked).toBe(true)
    expect(localStorage.getItem('row_tooltips_enabled:repairs')).toBe('false')
    await hover('tbody [data-row-tooltip-object]')
    expect(document.querySelector('[role="tooltip"]')?.textContent).toBe('Площадка № 2')
})

describe('Additional Services list export', () => {
    it('requires export permission independently of Add and Delete', async () => {
        await renderList(viewPermission, addPermission, deletePermission)

        expect(downloadButton()).toBeNull()
        expect(button('Добавить')).not.toBeNull()
        expect(button('Удалить')).not.toBeNull()
        expect(fetchExport).not.toHaveBeenCalled()

        await renderList(viewPermission, exportPermission)
        expect(downloadButton()).not.toBeNull()
        const toggle = container.querySelector('[role="switch"]')
        expect(toggle.labels[0].nextElementSibling?.contains(downloadButton())).toBe(true)
        expect(button('Добавить')).toBeNull()
        expect(button('Удалить')).toBeNull()
        expect(fetchExport).not.toHaveBeenCalled()
    })

    it('exports once using applied filters from any page and blocks conflicting actions until saving finishes', async () => {
        vi.useFakeTimers({ toFake: ['Date'] })
        vi.setSystemTime(new Date(2026, 11, 1, 12))
        const savedFilters = {
            dateFrom: '2026-11-01',
            dateTo: '2026-11-30',
            status: 'open',
            customerId: 7,
            objectId: 3,
            directions: ['delivery', 'return'],
            carrierId: 8,
            rentalContractId: 6,
            itemName: 'доставка',
            // Old persisted filters are ignored when hydrating the current UI.
            providers: ['carrier'],
            types: ['site_work_repair_company'],
            compositions: ['both'],
        }
        localStorage.setItem(storageKey, JSON.stringify(savedFilters))
        await renderList(viewPermission, exportPermission, addPermission, deletePermission)
        await click(button('Следующая страница'))
        await waitForRender(() => {
            expect(selectedPage()).toBe('2')
            expect(button('Предыдущая страница').disabled).toBe(false)
        })

        await click(filterButton())
        await act(async () => {
            const input = itemNameInput()
            const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
            setValue.call(input, 'монтаж')
            input.dispatchEvent(new Event('input', { bubbles: true }))
        })
        expect(itemNameInput().value).toBe('монтаж')

        const request = deferred()
        const save = deferred()
        fetchExport.mockReturnValueOnce(request.promise)
        vi.mocked(exportAdditionalServicesToExcel).mockReturnValueOnce(save.promise)
        await act(async () => {
            const download = downloadButton()
            download.click()
            download.click()
        })

        expect(fetchExport).toHaveBeenCalledExactlyOnceWith({
            date_from: '2026-11-01',
            date_to: '2026-12-01',
            status: 'open',
            customer_id: 7,
            object_id: 3,
            direction: 'delivery,return',
            carrier_id: 8,
            rental_contract_id: 6,
            item_name: 'доставка',
        })
        expect(container.querySelector('[role="progressbar"]')).not.toBeNull()
        expect(filterButton().disabled).toBe(true)
        for (const label of ['Добавить', 'Удалить', 'Сбросить', 'Предыдущая страница']) {
            const control = button(label)
            expect(control?.disabled, label).toBe(true)
            await click(control)
        }
        expect(button('Применить').closest('[inert]')).not.toBeNull()
        await click(button('Применить'))
        await click(container.querySelector('tbody tr'))
        expect(container.querySelector('output').textContent).toBe(listPath)
        expect(selectedPage()).toBe('2')
        expect(JSON.parse(localStorage.getItem(storageKey))).toEqual(savedFilters)

        await act(async () => request.resolve({ data: exportedRows }))
        expect(exportAdditionalServicesToExcel).toHaveBeenCalledExactlyOnceWith(
            exportedRows,
            {
                dateFrom: savedFilters.dateFrom,
                dateTo: '2026-12-01',
                status: savedFilters.status,
                customerId: savedFilters.customerId,
                objectId: savedFilters.objectId,
                directions: savedFilters.directions,
                carrierId: savedFilters.carrierId,
                rentalContractId: savedFilters.rentalContractId,
                itemName: savedFilters.itemName,
            },
        )
        expect(button('Предыдущая страница').disabled).toBe(true)

        await act(async () => save.resolve())
        await waitForRender(() => {
            expect(alert()?.textContent).toContain('Экспортировано заявок: 2')
            expect(button('Предыдущая страница').disabled).toBe(false)
            expect(filterButton().disabled).toBe(false)
        })
        await click(container.querySelector('tbody tr'))
        expect(container.querySelector('output').textContent).toBe(`${listPath}/11`)
    })

    it.each([
        ['no rows', () => fetchExport.mockResolvedValueOnce({ data: [] }), 'Нет заявок для экспорта.'],
        ['an export failure', () => fetchExport.mockRejectedValueOnce({
            response: { status: 403, data: { detail: 'Недостаточно прав.' } },
        }), 'Недостаточно прав.'],
    ])('reports %s and allows another export', async (_label, arrange, message) => {
        await renderList(viewPermission, exportPermission)
        arrange()

        await click(downloadButton())
        await waitForRender(() => {
            expect(alert()?.textContent).toContain(message)
            expect(container.querySelector('[role="progressbar"]')).toBeNull()
        })
        expect(exportAdditionalServicesToExcel).not.toHaveBeenCalled()

        await click(downloadButton())
        await waitForRender(() => expect(alert()?.textContent).toContain('Экспортировано заявок: 2'))
        expect(fetchExport).toHaveBeenCalledTimes(2)
        expect(exportAdditionalServicesToExcel).toHaveBeenCalledTimes(1)
    })
})

it('collapses only after valid submission and preserves both dates on reset', async () => {
    await renderList(viewPermission)
    await click(filterButton())
    const date = container.querySelector('input[name="dateTo"]')
    date.setCustomValidity('Invalid date')
    await click(button('Применить'))
    expect(filterButton().getAttribute('aria-expanded')).toBe('true')
    date.setCustomValidity('')
    const period = { dateFrom: '2026-01-03', dateTo: '2026-01-12' }
    for (const [field, value] of Object.entries(period)) {
        const input = container.querySelector(`input[name="${field}"]`)
        await act(async () => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
            input.dispatchEvent(new Event('input', { bubbles: true }))
        })
    }
    await click(button('Применить'))
    expect(filterButton().getAttribute('aria-expanded')).toBe('false')
    await waitForRender(() => expect(button('Сбросить').disabled).toBe(false))
    await click(button('Сбросить'))
    expect(JSON.parse(localStorage.getItem(storageKey))).toMatchObject(period)
})

it('shows only applied filters in the summary and removes them on reset', async () => {
    localStorage.setItem(storageKey, JSON.stringify({
        status: 'open', directions: ['delivery', 'return'], itemName: '   ',
    }))
    await renderList(viewPermission)
    const labels = () => [...filterButton().parentElement.querySelectorAll('p')]
        .map((element) => element.textContent)
        .filter((text) => text.endsWith(':'))
    expect(labels()).toEqual(['Период:', 'Статус:', 'Направление:'])
    expect(filterButton().parentElement.textContent).toContain('Доставка оборудования, Возврат оборудования')
    await click(button('Сбросить'))
    expect(labels()).toEqual(['Период:'])
})

it('requests the selected page size from page one without changing filters', async () => {
    localStorage.setItem(storageKey, JSON.stringify({ status: 'open' }))
    await renderList(viewPermission)
    expect(container.textContent).toContain('1–10 из 11')
    await click(button('Следующая страница'))
    await waitForRender(() => expect(container.textContent).toContain('11–11 из 11'))
    const size = container.querySelector('.MuiTablePagination-root [role="combobox"]')
    vi.spyOn(size.parentElement, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 80, 32))
    await act(async () => size.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
    await click([...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === '50'))
    await waitForRender(() => expect(container.textContent).toContain('1–11 из 11'))
    const calls = api.get.mock.calls.filter(([url]) => url === additionalServicePaths.list)
    expect(calls.map(([, { params }]) => [params.page, params.page_size, params.status]))
        .toEqual([[1, 10, 'open'], [2, 10, 'open'], [1, 50, 'open']])
    expect(button('Следующая страница').disabled).toBe(true)
})
