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
let draftFilterChange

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
vi.mock('../../components/AppSelectField.jsx', () => ({
    default: ({ id, label, value, options = [], disabled, onChange }) => (
        <label htmlFor={id}>
            {label}
            <select
                id={id}
                value={value}
                disabled={disabled}
                onChange={(event) =>
                    onChange(options.find((option) => String(option.id) === event.target.value)?.id ?? '')
                }
            >
                <option value="">Все</option>
                {options.map((option) => (
                    <option key={option.id} value={option.id}>
                        {option.name}
                    </option>
                ))}
            </select>
        </label>
    ),
}))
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
vi.mock('./hooks/useOrdersFilters.js', () => ({
    useOrdersFilters: () => ({
        formattedFilters: { customerId: '' },
        draftFilters: { customerId: '', warehouseId: '', productId: '', samples: false, no_upd: false },
        applyFilters: vi.fn(),
        handleDraftFilterChange: (...args) => draftFilterChange(...args),
        handleDateBlur: vi.fn(),
    }),
}))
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
                customer_objects: [{ id: 15 }],
            },
        ],
        warehouses: [],
        products: [],
    }
    orders = [{ id: 42 }]
    ordersQuery = vi.fn()
    draftFilterChange = vi.fn()
    vi.mocked(useGetCustomers).mockClear()
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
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

it('filters orders from authorized order resources without calling the customer directory', async () => {
    await renderPage()

    expect(container.querySelector('#orders-customer option[value="14"]')?.textContent).toBe('Покупатель')
    expect(useGetCustomers).not.toHaveBeenCalled()
    expect(ordersQuery).toHaveBeenCalledWith({ customerId: '' })
    expect(container.querySelector('[data-testid="order-list"]')?.textContent).toContain('Заявка №42')

    await act(async () => {
        const select = container.querySelector('#orders-customer')
        select.value = '14'
        select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(draftFilterChange).toHaveBeenCalledWith('customerId', 14)
})

it('preserves customer filtering for a user who also has customer-directory permission', async () => {
    permissions = [PERMISSIONS.orders.view, PERMISSIONS.customers.view]
    await renderPage()

    expect(container.querySelector('#orders-customer option[value="14"]')?.textContent).toBe('Покупатель')
    expect(container.querySelector('[data-testid="order-list"]')?.textContent).toContain('Заявка №42')
    expect(useGetCustomers).not.toHaveBeenCalled()
})

it('disables only the customer filter when authorized resources have no choices', async () => {
    resources = { customers: [], warehouses: [], products: [] }
    await renderPage()

    expect(container.querySelector('#orders-customer').disabled).toBe(true)
    expect(container.querySelector('#orders-warehouse').disabled).toBe(false)
    expect(container.querySelector('[data-testid="order-list"]')?.textContent).toContain('Заявка №42')
})

it('keeps invalid filters open and allows reopening after a valid submission', async () => {
    await renderPage()
    const toggle = container.querySelector('[aria-controls="order-filters"]')
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    await act(async () => toggle.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    const date = container.querySelector('#orders-date-to')
    const submit = container.querySelector('#order-filters button[aria-label="Применить"], #order-filters [aria-label="Применить"] button')
    date.setCustomValidity('Invalid date')
    await act(async () => submit.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    date.setCustomValidity('')
    await act(async () => submit.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    await act(async () => toggle.click())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
})
