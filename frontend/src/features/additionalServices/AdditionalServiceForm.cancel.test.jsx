import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import AdditionalServiceForm from './AdditionalServiceForm.jsx'
import { validateForm } from './utils/additionalServices.logic.js'

const LIST_PATH = '/additional-services'
const savedRequest = {
    id: 42,
    service_date: '2026-11-17',
    customer: 1,
    construction_object: 2,
    rental_contract: 3,
    carrier: 4,
    items: [{
        id: 5,
        category: 'transport',
        name: 'Транспортная услуга',
        quantity: '1.000',
        cost_per_unit: '100.00',
        price_per_unit: '0.00',
    }],
}

const { createRequest, updateRequest } = vi.hoisted(() => ({
    createRequest: vi.fn(),
    updateRequest: vi.fn(),
}))

vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('../../pages/auth/context/useAuth.js', () => ({
    useAuth: () => ({ hasPermission: () => true }),
}))
vi.mock('../customers/utils/customers.queries.js', () => ({
    useGetCustomers: () => ({ data: [] }),
    useGetCustomerObjects: () => ({ data: [] }),
    useGetCustomerContracts: () => ({ data: [] }),
}))
vi.mock('./components/AdditionalServiceItems.jsx', () => ({ default: () => null }))
vi.mock('./utils/additionalServices.queries.js', () => ({
    useAdditionalService: (id) => ({ data: id ? savedRequest : undefined }),
    useAdditionalServiceProviders: () => ({ data: [] }),
    useCreateAdditionalService: () => ({ mutateAsync: createRequest, isPending: false }),
    useUpdateAdditionalService: () => ({ mutateAsync: updateRequest, isPending: false }),
}))
vi.mock('./utils/additionalServices.logic.js', async (importOriginal) => {
    const actual = await importOriginal()
    return { ...actual, validateForm: vi.fn(actual.validateForm) }
})

let container
let root
let router
let submitEvent

beforeEach(() => {
    vi.clearAllMocks()
    submitEvent = vi.fn()
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    router.dispose()
    container.remove()
})

async function renderForm(path) {
    router = createMemoryRouter([
        { path: LIST_PATH, element: <h1>Заявки на дополнительные услуги</h1> },
        { path: '/additional-services/create', element: <AdditionalServiceForm /> },
        { path: '/additional-services/:id', element: <AdditionalServiceForm /> },
    ], { initialEntries: [path] })
    await act(async () => root.render(<RouterProvider router={router} />))
    container.querySelector('form').addEventListener('submit', submitEvent)
}

function button(label, scope = container) {
    const element = [...scope.querySelectorAll('button')].find((item) => item.textContent === label)
    expect(element).toBeDefined()
    return element
}

async function clickCancel() {
    const cancel = button('Отмена')
    expect(cancel.type).toBe('button')
    await act(async () => cancel.click())
}

function expectList() {
    expect(router.state.location.pathname).toBe(LIST_PATH)
    expect(container.querySelector('h1')?.textContent).toBe('Заявки на дополнительные услуги')
    expect(createRequest).not.toHaveBeenCalled()
    expect(updateRequest).not.toHaveBeenCalled()
}

describe.each([
    ['create', '/additional-services/create'],
    ['edit', '/additional-services/42'],
])('Additional Services Cancel in %s mode', (_mode, path) => {
    it('returns directly to the list when the form is unchanged', async () => {
        await renderForm(path)
        await clickCancel()

        expectList()
        expect(document.querySelector('[role="dialog"]')).toBeNull()
        expect(submitEvent).not.toHaveBeenCalled()
        expect(validateForm).not.toHaveBeenCalled()
    })

    it('confirms before discarding changes even with a required-field error', async () => {
        await renderForm(path)
        const date = container.querySelector('input[type="date"][required]')
        expect(date.value).not.toBe('')
        await act(async () => {
            const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
            setValue.call(date, '')
            date.dispatchEvent(new Event('input', { bubbles: true }))
        })
        expect(date.validity.valueMissing).toBe(true)

        await act(async () => button('Сохранить').click())
        expect(container.querySelector('[role="alert"]')?.textContent).toContain('Укажите дату услуги.')
        expect(submitEvent).toHaveBeenCalledTimes(1)
        expect(validateForm).toHaveBeenCalledTimes(1)

        await clickCancel()
        expect(router.state.location.pathname).toBe(path)
        const dialog = document.querySelector('[role="dialog"]')
        expect(dialog?.textContent).toContain('Есть несохранённые изменения')
        await act(async () => button('Остаться', dialog).click())
        expect([...router.state.blockers.values()].map((blocker) => blocker.state)).toEqual(['unblocked'])
        expect(router.state.location.pathname).toBe(path)
        expect(date.value).toBe('')

        await clickCancel()
        await act(async () => button('Уйти', document.querySelector('[role="dialog"]')).click())

        expectList()
        expect(submitEvent).toHaveBeenCalledTimes(1)
        expect(validateForm).toHaveBeenCalledTimes(1)
    })
})
