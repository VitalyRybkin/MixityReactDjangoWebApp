import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { useGetCustomers } from '../features/customers/utils/customers.queries.js'

import Home from './Home.jsx'
import { PERMISSIONS } from './auth/permissions.js'

const navigate = vi.fn()
const deleteOrder = vi.fn()
const order = { id: 42, status: 'completed' }
const copySelector = 'button[aria-label="Копировать заявку"]'
const deleteSelector = '[data-testid="DeleteIcon"]'
let container
let root
let permissions
let locks
let actions
let sidebarCustomers
let orderResources

vi.mock('react-router-dom', async (importOriginal) => ({
    ...(await importOriginal()),
    useNavigate: () => navigate,
}))
vi.mock('@mui/x-data-grid', () => ({
    DataGrid: ({ rows, columns, onRowClick }) => {
        actions = columns.find(({ field }) => field === 'actions')
        return (
            <div data-grid>
                {rows.map((row) => (
                    <div key={row.id} onClick={() => onRowClick({ row })}>
                        {actions?.renderCell({ row })}
                    </div>
                ))}
            </div>
        )
    },
}))
vi.mock('../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('./components/CustomPagination.jsx', () => ({ default: () => null }))
vi.mock('./components/FilterSidebar.jsx', () => ({
    default: ({ customers = [] }) => {
        sidebarCustomers = customers
        return null
    },
}))
vi.mock('./auth/context/useAuth.js', () => ({
    useAuth: () => ({ hasPermission: (permission) => permissions.includes(permission) }),
}))
vi.mock('../features/customers/utils/customers.queries.js', () => ({
    useGetCustomers: vi.fn(() => ({ data: [] })),
}))
vi.mock('../features/orders/hooks/useOrdersFilters.js', () => ({
    useOrdersFilters: () => ({ formattedFilters: {}, draftFilters: {} }),
}))
vi.mock('../features/orders/utils/orders.queries.js', () => ({
    useGetOrders: () => ({ data: [order], isPending: locks.loading }),
    useGetOrderResources: () => ({ data: orderResources }),
    useDeleteOrder: () => ({ mutate: deleteOrder, isPending: locks.deleting }),
    useExportOrders: () => ({ isFetching: locks.exporting }),
    useUploadUpd: () => ({ isPending: locks.uploading }),
    viewUpd: vi.fn(),
}))
vi.mock('./utils/exportOrders.js', () => ({ formatFilteringDate: () => '', prepareOrdersExcelFile: vi.fn() }))
vi.mock('./utils/exportPowerOfAttorney.jsx', () => ({
    getAssignedDriverName: vi.fn(),
    preparePowerOfAttorneyFiles: vi.fn(),
}))
vi.mock('./utils/exportQualityPassports.jsx', () => ({ prepareQualityPassportFiles: vi.fn() }))

beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    locks = {}
    sidebarCustomers = undefined
    orderResources = {
        customers: [
            {
                id: 8,
                name: 'Покупатель',
                contacts: [{ name: 'Лишние данные' }],
                customer_objects: [{ id: 9 }],
            },
        ],
        warehouses: [],
    }
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.clearAllMocks()
})

const renderHome = async (...allowed) => {
    permissions = allowed.map((name) => PERMISSIONS.orders[name])
    await act(async () =>
        root.render(
            <MemoryRouter>
                <Home />
            </MemoryRouter>,
        ),
    )
}

const layouts = [
    ['desktop', '[data-grid]'],
    ['mobile', '.MuiCard-root'],
]

it.each(layouts)('copies from a completed %s order without delete or change permission', async (_, selector) => {
    await renderHome('view', 'add')
    const layout = container.querySelector(selector)
    expect(layout.querySelector(deleteSelector)).toBeNull()
    await act(async () => layout.querySelector(copySelector).click())
    expect(navigate).toHaveBeenCalledExactlyOnceWith('/orders/create?copyFrom=42', { state: { from: '/' } })
    expect(deleteOrder).not.toHaveBeenCalled()
})

it.each(layouts)('places Copy before Delete on %s and still requires deletion confirmation', async (_, selector) => {
    await renderHome('view', 'add', 'delete')
    expect(actions).toMatchObject({ headerName: 'Действия', sortable: false, filterable: false })
    const layout = container.querySelector(selector)
    const buttons = layout.querySelectorAll('button')
    expect(buttons[0].matches(copySelector)).toBe(true)
    expect(buttons[1].querySelector(deleteSelector)).not.toBeNull()
    await act(async () => buttons[1].click())
    const dialog = document.querySelector('[role="dialog"]')
    expect(dialog.textContent).toContain('Заявка №42 будет удалена')
    expect(navigate).not.toHaveBeenCalled()
    expect(deleteOrder).not.toHaveBeenCalled()
    const confirm = [...dialog.querySelectorAll('button')].find((button) => button.textContent === 'Удалить')
    await act(async () => confirm.click())
    expect(deleteOrder).toHaveBeenCalledExactlyOnceWith(42, expect.any(Object))
})

it('preserves delete and open actions without create permission', async () => {
    await renderHome('view', 'change', 'delete')
    expect(container.querySelector(copySelector)).toBeNull()
    expect(container.querySelectorAll(deleteSelector)).toHaveLength(2)
    await act(async () => container.querySelector('.MuiCard-root [role="button"]').click())
    expect(navigate).toHaveBeenCalledExactlyOnceWith('/orders/42/edit')
})

it('keeps the mobile UPD file picker independent of Copy and opening the order', async () => {
    await renderHome('view', 'add', 'manageUpd')
    const card = container.querySelector('.MuiCard-root')
    const pickFile = vi.spyOn(card.querySelector('input[type="file"]'), 'click')
    expect(card.querySelector(copySelector)).not.toBeNull()
    await act(async () => card.querySelector('[data-testid="FileUploadOutlinedIcon"]').closest('button').click())
    expect(pickFile).toHaveBeenCalledOnce()
    expect(navigate).not.toHaveBeenCalled()
})

it('keeps ordinary order creation available without source access', async () => {
    await renderHome('add')
    expect(container.querySelector(copySelector)).toBeNull()
    expect(actions).toBeUndefined()
    await act(async () => container.querySelector('[data-testid="AddIcon"]').closest('button').click())
    expect(navigate).toHaveBeenCalledExactlyOnceWith('/orders/create', { state: { from: '/' } })
})

it('uses only order-authorized customer names in filters without requesting the customer directory', async () => {
    await renderHome('view')

    expect(sidebarCustomers).toEqual([{ id: 8, name: 'Покупатель' }])
    expect(useGetCustomers).not.toHaveBeenCalled()
    expect(container.querySelector('[data-grid]')).not.toBeNull()
})

it('keeps the order list available when order resources contain no customer choices', async () => {
    orderResources = { customers: [], warehouses: [] }
    await renderHome('view')

    expect(sidebarCustomers).toEqual([])
    expect(container.querySelector('[data-grid]')).not.toBeNull()
})

it.each(['exporting', 'loading', 'uploading', 'deleting'])('locks both copy actions while %s', async (lock) => {
    locks[lock] = true
    await renderHome('view', 'add', 'delete')
    expect(container.querySelector(copySelector)).toBeNull()
})
