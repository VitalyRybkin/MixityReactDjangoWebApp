import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api from '../../api.js'
import { AuthContext } from '../../pages/auth/context/useAuth.js'

import CatalogPrices from './CatalogPrices.jsx'
import { productKeys } from './utils/catalog.queries.js'

vi.mock('../../api.js', () => ({ default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() } }))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))

const product = '/api/catalog/products/7/'
const sales = product + 'sales-prices/'
const purchases = product + 'purchase-prices/'
const customers = '/api/orders/customers/'
const alpha = { id: 1, name: 'Альфа' }
const beta = { id: 2, name: 'Бета' }
const park = { id: 42, name: 'Парк', customer: 1 }
const house = { id: 43, name: 'Дом', customer: 1 }
const school = { id: 44, name: 'Школа', customer: 2 }
const warehouse = { id: 9, name: 'Главный склад' }
const sale = { id: 91, customer: alpha, construction_object: house, date: '2026-11-20', sale_price: '1234.50' }
const purchase = { id: 92, warehouse, date: '2026-11-20', purchase_price: '310.00' }
const read = [
    'catalog.view_product',
    'catalog.view_salespricehistory',
    'order.view_customer',
    'order.view_constructionobject',
]
const write = ['catalog.add_salespricehistory', 'catalog.change_salespricehistory', 'catalog.delete_salespricehistory']
const page = (results, count = results.length) => ({ count, results })
const key = (object, number = 1) => productKeys.salesPrices('7', object.id, number)

let container, root, client, histories, getHistory
const buttons = (scope = container) => [...scope.querySelectorAll('button')]
const button = (text, scope) => buttons(scope).find((item) => item.textContent.startsWith(text))
const dialog = () => document.querySelector('[role="dialog"]')
const add = () => container.querySelector('[data-testid="AddIcon"]')?.closest('button')
const remove = () => dialog().querySelector('[data-testid="DeleteIcon"]')?.closest('button')
const submit = () => dialog().querySelector('[type="submit"]')
const combos = () => dialog().querySelectorAll('[role="combobox"]')
const options = () => [...document.querySelectorAll('[role="option"]')]
const historyCalls = () => api.get.mock.calls.filter(([url]) => url === sales).map(([, config]) => config.params)
const until = async (ready) => {
    for (let attempt = 0; attempt < 150; attempt++) {
        if (ready()) return
        await act(async () => new Promise((resolve) => setTimeout(resolve, 10)))
    }
    expect(ready(), document.body.textContent).toBeTruthy()
}
const click = async (element) => {
    expect(element).toBeTruthy()
    await act(async () => element.click())
}
const change = async (field, value) => {
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value)
        field.dispatchEvent(new Event('input', { bubbles: true }))
    })
}
const openOptions = async (index) => {
    await act(async () => {
        const input = combos()[index]
        input.focus()
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    })
    await until(() => options().length)
}
const choose = async (label) => click(options().find((item) => item.textContent === label))

beforeEach(() => {
    vi.resetAllMocks()
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    histories = { 42: page([]), 43: page([sale]), 44: page([]) }
    getHistory = ({ construction_object }) => histories[construction_object]
    api.get.mockImplementation(async (url, config) => {
        if (url === product) return { data: { id: 7, name: 'Бетон' } }
        if (url === customers) return { data: [beta, alpha] }
        if (url === customers + '1/construction_objects/') return { data: [park, house] }
        if (url === customers + '2/construction_objects/') return { data: [school] }
        if (url === '/api/stocks/') return { data: [warehouse] }
        if (url === sales) return { data: await getHistory(config.params) }
        if (url === purchases) return { data: page([purchase]) }
        if (
            url === '/api/orders/construction_objects/42/prices/' ||
            url === '/api/orders/construction_objects/44/prices/'
        )
            return { data: [] }
        if (url === '/api/orders/construction_objects/43/prices/')
            return { data: [{ id: sale.id, sale_price: sale.sale_price }] }
        throw new Error('Unexpected URL ' + url)
    })
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    client.clear()
})

async function renderPrices(permissions = [...read, ...write]) {
    const auth = { hasPermission: (permission) => permissions.includes(permission) }
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <AuthContext.Provider value={auth}>
                    <MemoryRouter initialEntries={['/catalog/products/7']}>
                        <Routes>
                            <Route path="/catalog/products/:id" element={<CatalogPrices />} />
                        </Routes>
                    </MemoryRouter>
                </AuthContext.Provider>
            </QueryClientProvider>,
        ),
    )
    await until(() => button(warehouse.name))
}
async function expandAlpha() {
    await click(button(alpha.name))
    await until(() => button(house.name))
}
async function viewHouse(permissions) {
    await renderPrices(permissions)
    await expandAlpha()
    await click(button(house.name))
    await until(() => button('20.11.2026'))
}

it('sorts customer groups and their objects, searches customers and marks missing prices without fetching histories', async () => {
    await renderPrices([...read, 'order.view_order'])
    const labels = (attribute) =>
        [...container.querySelectorAll('button[' + attribute + ']')].map((item) => item.textContent)
    expect(labels('aria-expanded')).toEqual(['Альфа', 'Бета'])
    await expandAlpha()
    await until(() => button(park.name).textContent.includes('Нет цен'))
    expect(labels('aria-pressed')).toEqual(['Дом', 'ПаркНет цен'])
    expect(api.get).toHaveBeenCalledWith(
        '/api/orders/construction_objects/42/prices/',
        expect.objectContaining({ params: { products: '7' } }),
    )
    expect(historyCalls()).toEqual([])
    await change(container.querySelector('input'), ' бЕТ ')
    expect(labels('aria-expanded')).toEqual(['Бета'])
    await click(button(beta.name))
    await until(() => button(school.name)?.textContent.includes('Нет цен'))
    expect(labels('aria-pressed')).toEqual(['ШколаНет цен'])
})

it('keeps same-customer histories independent, preserves date order and shows an empty object without Order access', async () => {
    histories[43] = page([sale, { ...sale, id: 90, date: '2026-11-01', sale_price: '20.00' }])
    await viewHouse()
    expect(container.querySelector('h5').parentElement.textContent).toBe('АльфаДом')
    expect(container.textContent.replace(/\s/g, ' ')).toContain('20.11.20261 234,50 ₽01.11.202620,00 ₽')
    await click(button(park.name))
    await until(() => container.textContent.includes('Для этого объекта цены продажи ещё не указаны'))
    expect(button(park.name).textContent).toContain('Нет цен')
    expect(button('20.11.2026')).toBeUndefined()
    expect(historyCalls()).toEqual([
        { construction_object: 43, page: 1 },
        { construction_object: 42, page: 1 },
    ])
    expect(client.getQueryData(key(house))).toEqual(histories[43])
    expect(client.getQueryData(key(park))).toEqual(page([]))
    expect(api.get.mock.calls.some(([url]) => url.startsWith('/api/orders/construction_objects/'))).toBe(false)
})

it('discards a late response after rapid switching, resets pagination and never displays another object’s rows', async () => {
    let resolve
    const pending = new Promise((done) => {
        resolve = done
    })
    histories[43] = page([sale], 11)
    histories[42] = page([{ ...sale, id: 93, construction_object: park, sale_price: '400.00' }])
    getHistory = ({ construction_object, page }) => (page === 2 ? pending : histories[construction_object])
    await viewHouse()
    await click(button('2', container.querySelector('nav')))
    await until(() => historyCalls().length === 2)
    const signal = api.get.mock.calls.filter(([url]) => url === sales)[1][1].signal
    await click(button(park.name))
    expect(container.textContent).not.toContain('234,50 ₽')
    await until(() => button('20.11.2026')?.textContent.includes('400,00 ₽'))
    expect(signal.aborted).toBe(true)
    expect(historyCalls().at(-1)).toEqual({ construction_object: 42, page: 1 })
    await act(async () => resolve(page([{ ...sale, date: '2026-10-30' }], 11)))
    expect(button('30.10.2026')).toBeUndefined()
    expect(client.getQueryData(key(house, 2))).toBeUndefined()
    expect(button(park.name).getAttribute('aria-pressed')).toBe('true')
    expect(button('20.11.2026').textContent).toContain('400,00 ₽')
    await click(button(house.name))
    expect(container.textContent).not.toContain('400,00 ₽')
    await until(() => button('20.11.2026')?.textContent.includes('234,50 ₽'))
    expect(client.getQueryData(key(park))).toEqual(histories[42])
    expect(client.getQueryData(key(house))).toEqual(histories[43])
})

it('requires a customer and a matching object, resets on customer change, and selects the created price’s object', async () => {
    await viewHouse()
    await click(add())
    expect([...combos()].map((input) => input.value)).toEqual(['Альфа', 'Дом'])
    await openOptions(1)
    expect(options().map((item) => item.textContent)).toEqual(['Дом', 'Парк'])
    await choose('Парк')
    await change(dialog().querySelector('[type="date"]'), '2026-12-15')
    await change(dialog().querySelector('[type="number"]'), '55.25')
    await openOptions(0)
    await choose('Бета')
    expect(combos()[1].value).toBe('')
    expect(submit().disabled).toBe(true)
    await click(combos()[0].closest('.MuiAutocomplete-root').querySelector('.MuiAutocomplete-clearIndicator'))
    expect(combos()[1].disabled).toBe(true)
    expect(submit().disabled).toBe(true)
    await openOptions(0)
    await choose('Бета')
    expect(combos()[1].value).toBe('')
    expect(submit().disabled).toBe(true)
    await act(async () =>
        dialog()
            .querySelector('form')
            .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })),
    )
    expect(api.post).not.toHaveBeenCalled()
    await openOptions(1)
    expect(options().map((item) => item.textContent)).toEqual(['Школа'])
    await choose('Школа')
    const created = { id: 95, date: '2026-12-15', customer: beta, construction_object: school, sale_price: '55.25' }
    api.post.mockImplementation(async () => {
        histories[44] = page([created])
        return { data: created }
    })
    client.setQueryData(key(school, 2), page([]))
    await click(submit())
    await until(() => button('15.12.2026'))
    expect(api.post).toHaveBeenCalledWith(sales, { construction_object: 44, date: '2026-12-15', sale_price: '55.25' })
    expect(container.querySelector('h5').parentElement.textContent).toBe('БетаШкола')
    expect(button(school.name).getAttribute('aria-pressed')).toBe('true')
    expect(client.getQueryState(key(school, 2)).isInvalidated).toBe(true)
    expect(client.getQueryState(key(house)).isInvalidated).toBe(false)
    expect(historyCalls().length).toBe(2)
})

it('retains native date and decimal validation and displays the backend duplicate-date error', async () => {
    await viewHouse()
    await click(add())
    const date = dialog().querySelector('[type="date"]')
    const price = dialog().querySelector('[type="number"]')
    expect(date.required && price.required).toBe(true)
    await change(date, '')
    expect(date.checkValidity()).toBe(false)
    await change(date, sale.date)
    for (const invalid of ['-1', '0.001']) {
        await change(price, invalid)
        expect(price.checkValidity()).toBe(false)
    }
    await change(price, '0')
    const message = 'Цена продажи для этого объекта на указанную дату уже существует.'
    api.post.mockRejectedValueOnce({
        response: { status: 400, data: { errors: { date: [message] }, messages: [message] } },
    })
    await click(submit())
    await until(() => dialog()?.textContent.includes(message))
    expect(api.post).toHaveBeenCalledWith(sales, { construction_object: 43, date: sale.date, sale_price: '0' })
    expect(historyCalls()).toHaveLength(1)
})

it('locks the customer and object on edit and invalidates only the edited object’s pages and availability', async () => {
    await viewHouse()
    const available = [...productKeys.objectPrices('7', house.id), 'available']
    client.setQueryData(key(house, 2), page([]))
    client.setQueryData(key(park), page([]))
    client.setQueryData(available, true)
    await click(button('20.11.2026'))
    expect(combos()).toHaveLength(0)
    expect(dialog().textContent).toContain('ПокупательАльфа')
    expect(dialog().textContent).toContain('Строительный объектДом')
    await change(dialog().querySelector('[type="number"]'), '600.50')
    await change(dialog().querySelector('[type="date"]'), '2026-11-23')
    api.patch.mockImplementation(async (_, payload) => {
        const edited = { ...sale, ...payload }
        histories[43] = page([edited])
        return { data: edited }
    })
    await click(submit())
    await until(() => button('23.11.2026'))
    expect(api.patch).toHaveBeenCalledWith('/api/catalog/sales-prices/91/', {
        date: '2026-11-23',
        sale_price: '600.50',
    })
    expect(button('23.11.2026').textContent).toContain('600,50 ₽')
    expect(client.getQueryState(key(house, 2)).isInvalidated).toBe(true)
    expect(client.getQueryState(available).isInvalidated).toBe(true)
    expect(client.getQueryState(key(park)).isInvalidated).toBe(false)
})

it('confirms deletion and refreshes only this object, including its empty indicator', async () => {
    await viewHouse()
    client.setQueryData(key(house, 2), page([]))
    client.setQueryData(key(park), page([]))
    api.delete.mockImplementation(async () => {
        histories[43] = page([])
    })
    await click(button('20.11.2026'))
    await click(remove())
    expect(api.delete).not.toHaveBeenCalled()
    await click(button('Удалить', document.querySelectorAll('[role="dialog"]')[1]))
    await until(() => container.textContent.includes('ещё не указаны'))
    expect(api.delete).toHaveBeenCalledWith('/api/catalog/sales-prices/91/')
    expect(button(house.name).textContent).toContain('Нет цен')
    expect(client.getQueryState(key(house, 2)).isInvalidated).toBe(true)
    expect(client.getQueryState(key(park)).isInvalidated).toBe(false)
})

it('hides mutations for readers even when they can change products', async () => {
    await viewHouse([...read, 'catalog.change_product', 'catalog.add_product', 'catalog.delete_product'])
    expect(add()).toBeFalsy()
    expect(button('20.11.2026').disabled).toBe(true)
    await click(button('20.11.2026'))
    expect(dialog()).toBeNull()
})

it.each([
    ['change', true, false],
    ['delete', false, true],
])('respects independent %s permission in the sale dialog', async (permission, canSave, canDelete) => {
    await viewHouse([...read, 'catalog.' + permission + '_salespricehistory'])
    expect(add()).toBeFalsy()
    await click(button('20.11.2026'))
    expect(Boolean(submit())).toBe(canSave)
    expect(dialog().querySelector('[type="number"]').disabled).toBe(!canSave)
    expect(Boolean(remove())).toBe(canDelete)
})

it('keeps warehouse keys, history, creation, edits and deletion unchanged without sales permissions', async () => {
    await renderPrices(['catalog.view_product'])
    expect(container.textContent).not.toContain('Цены продажи')
    expect(api.get).not.toHaveBeenCalledWith(customers)
    await click(button(warehouse.name))
    await until(() => button('20.11.2026'))
    expect(button('20.11.2026').textContent).toContain('310,00 ₽')
    expect(api.get).toHaveBeenCalledWith(purchases, { params: { warehouse: 9, page: 1 } })
    const purchaseKey = ['purchase-prices', '7', 9, 1]
    expect(client.getQueryData(purchaseKey)).toEqual(page([purchase]))
    client.setQueryData(key(house), page([sale]))
    api.post.mockResolvedValue({ data: purchase })
    api.patch.mockResolvedValue({ data: purchase })
    await click(add())
    expect(combos()).toHaveLength(0)
    expect(dialog().textContent).toContain('СкладГлавный склад')
    await change(dialog().querySelector('[type="date"]'), '2026-11-21')
    await change(dialog().querySelector('[type="number"]'), '315.00')
    await click(submit())
    await until(() => !dialog())
    expect(api.post).toHaveBeenCalledWith(purchases, { warehouse: 9, date: '2026-11-21', purchase_price: '315.00' })
    await click(button('20.11.2026'))
    await change(dialog().querySelector('[type="number"]'), '312.50')
    await click(submit())
    await until(() => !dialog())
    expect(api.patch).toHaveBeenCalledWith('/api/catalog/purchase-prices/92/', {
        date: purchase.date,
        purchase_price: '312.50',
    })
    await click(button('20.11.2026'))
    await click(remove())
    await click(button('Удалить', document.querySelectorAll('[role="dialog"]')[1]))
    await until(() => !dialog())
    expect(api.delete).toHaveBeenCalledWith('/api/catalog/purchase-prices/92/')
    expect(api.get.mock.calls.filter(([url]) => url === purchases)).toHaveLength(4)
    expect(historyCalls()).toEqual([])
    expect(client.getQueryState(key(house)).isInvalidated).toBe(false)
})
