import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { useGetCustomers } from '../customers/utils/customers.queries.js'

import OrderFilteringPage from './OrderFilteringPage.jsx'

let container
let root
let permissions
let resources
let orders
let ordersQuery

vi.mock('@mui/x-data-grid', () => ({
    DataGrid: ({ rows, onRowClick }) => (
        <div data-testid="order-list">
            {rows.map((row) => (
                <button key={row.id} type="button" onClick={() => onRowClick({ row })}>
                    Заявка №{row.id}
                </button>
            ))}
        </div>
    ),
}))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('../../components/PageHeader.jsx', () => ({ default: () => null }))
vi.mock('../../components/ui/buttons/DownloadAction.jsx', () => ({ default: () => null }))
vi.mock('../../components/ui/feedback/AppSnackbar.jsx', () => ({ default: () => null }))
vi.mock('../../hooks/useUploadFile.js', () => ({ useFileUpload: () => () => {} }))
vi.mock('../../pages/auth/context/useAuth.js', () => ({
    useAuth: () => ({ hasPermission: (permission) => permissions.includes(permission) }),
}))
vi.mock('../../pages/components/CustomPagination.jsx', () => ({ default: () => null }))
vi.mock('../../pages/utils/exportOrders.js', () => ({ exportOrdersToExcel: vi.fn() }))
vi.mock('../../pages/utils/orders.date-filters.js', () => ({ formatDate: () => '2026-01-01' }))
vi.mock('../../utils/localeDataGridText.js', () => ({ localeText: {} }))
vi.mock('../customers/utils/customers.queries.js', () => ({ useGetCustomers: vi.fn() }))
vi.mock('./hooks/useViewUpd.js', () => ({ useViewUpd: () => vi.fn() }))
vi.mock('./utils/filtering_order.columns.jsx', () => ({ getFilterGridOrderColumns: () => [] }))
vi.mock('./utils/orders.queries.js', () => ({
    fetchExportOrders: vi.fn(),
    useGetOrderResources: () => ({ data: resources }),
    useGetOrders: (...args) => {
        ordersQuery(...args)
        return { data: orders, isPending: false }
    },
    useUploadUpd: () => ({ mutate: vi.fn(), isPending: false }),
}))

beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    permissions = [PERMISSIONS.orders.view]
    resources = {
        customers: [
            {
                id: 14,
                name: 'Покупатель',
                contacts: [{ name: 'Контакт' }],
                customer_objects: [{ id: 15, name: 'Школа', address: 'Лесная, 1' }],
            },
        ],
        warehouses: [],
        products: [],
    }
    orders = [{ id: 42 }]
    ordersQuery = vi.fn()
    vi.mocked(useGetCustomers).mockClear()
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    localStorage.removeItem('searching_orders_cache')
    vi.clearAllMocks()
})

const renderPage = async () => {
    await act(async () =>
        root.render(
            <MemoryRouter>
                <OrderFilteringPage />
            </MemoryRouter>,
        ),
    )
}

const options = () => [...document.querySelectorAll('[role="option"]')]

const searchFilter = async (id, text) => {
    const input = container.querySelector(`#${id}`)
    await act(async () => {
        input.focus()
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, text)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
}

const selectFilter = async (id, text, label) => {
    await searchFilter(id, text)
    expect(options().map((option) => option.textContent)).toEqual([label])
    await act(async () => options()[0].click())
}

it('searches authorized customers by name without calling the customer directory', async () => {
    resources.customers.push({ id: 16, name: 'Другой' })
    await renderPage()

    await selectFilter('orders-customer', 'куп', 'Покупатель')
    expect(useGetCustomers).not.toHaveBeenCalled()
    expect(ordersQuery).toHaveBeenCalledWith(expect.objectContaining({ customerId: '', constructionObjectId: '' }))
    expect(container.querySelector('[data-testid="order-list"]')?.textContent).toContain('Заявка №42')

    await applyFilters()
    expect(ordersQuery).toHaveBeenLastCalledWith(expect.objectContaining({ customerId: 14 }))
})

const applyFilters = async () => {
    await act(async () => container.querySelector('#order-filters').requestSubmit())
}

it('searches warehouses and products by name and applies their IDs together', async () => {
    resources.warehouses = [
        { id: 21, name: 'Северный склад' },
        { id: 22, name: 'Южный склад' },
    ]
    resources.products = [
        { id: 31, name: 'Песок' },
        { id: 32, name: 'Щебень' },
    ]
    await renderPage()

    await selectFilter('orders-warehouse', 'север', 'Северный склад')
    await selectFilter('orders-product', 'щеб', 'Щебень')
    expect(ordersQuery).toHaveBeenLastCalledWith(expect.objectContaining({ warehouseId: '', productId: '' }))

    await applyFilters()
    expect(ordersQuery).toHaveBeenLastCalledWith(expect.objectContaining({ warehouseId: 21, productId: 32 }))
})

it('filters by object alone and clears incompatible objects when changing customer', async () => {
    resources.customers.push({ id: 16, name: 'Другой', customer_objects: [{ id: 17, name: 'Парк' }] })
    await renderPage()
    const field = container.querySelector('#orders-construction-object')
    await selectFilter(field.id, 'лесная', 'Школа [ Лесная, 1 ]')
    expect(ordersQuery).toHaveBeenLastCalledWith(expect.objectContaining({ constructionObjectId: '' }))
    await applyFilters()
    expect(ordersQuery).toHaveBeenLastCalledWith(expect.objectContaining({ customerId: '', constructionObjectId: 15 }))

    await selectFilter('orders-customer', 'куп', 'Покупатель')
    expect(field.value).toBe('Школа [ Лесная, 1 ]')
    await selectFilter('orders-customer', 'друг', 'Другой')
    expect(field.value).toBe('')
    await searchFilter(field.id, 'а')
    expect(options().map((option) => option.textContent)).toEqual(['Парк'])
    expect(container.textContent).toContain('Школа [ Лесная, 1 ]')
    await applyFilters()
    expect(ordersQuery).toHaveBeenLastCalledWith(expect.objectContaining({ customerId: 16, constructionObjectId: '' }))
    expect(container.textContent).not.toContain('Школа')
})

it('preserves customer filtering for a user who also has customer-directory permission', async () => {
    permissions = [PERMISSIONS.orders.view, PERMISSIONS.customers.view]
    await renderPage()

    await selectFilter('orders-customer', 'куп', 'Покупатель')
    expect(container.querySelector('[data-testid="order-list"]')?.textContent).toContain('Заявка №42')
    expect(useGetCustomers).not.toHaveBeenCalled()
})

it('disables customer and object filters when authorized resources have no choices', async () => {
    resources = { customers: [], warehouses: [], products: [] }
    await renderPage()

    expect(container.querySelector('#orders-customer').disabled).toBe(true)
    expect(container.querySelector('#orders-construction-object').disabled).toBe(true)
    expect(container.querySelector('#orders-warehouse').disabled).toBe(false)
    expect(container.querySelector('#orders-product').disabled).toBe(false)
    expect(container.querySelector('[data-testid="order-list"]')?.textContent).toContain('Заявка №42')
})

it('keeps invalid filters open and allows reopening after a valid submission', async () => {
    await renderPage()
    const toggle = container.querySelector('[aria-controls="order-filters"]')
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    await act(async () => toggle.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    const date = container.querySelector('#orders-date-to')
    const submit = container.querySelector(
        '#order-filters button[aria-label="Применить"], #order-filters [aria-label="Применить"] button',
    )
    date.setCustomValidity('Invalid date')
    await act(async () => submit.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    date.setCustomValidity('')
    await act(async () => submit.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    await act(async () => toggle.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
})
