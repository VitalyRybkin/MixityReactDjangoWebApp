import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import RepairRequestFormPage from './RepairRequestForm.jsx'

const navigate = vi.hoisted(() => vi.fn())
vi.mock('react-router-dom', async (importOriginal) => ({
    ...await importOriginal(),
    useNavigate: () => navigate,
}))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('../../components/PageHeaderCreateUpdate.jsx', () => ({
    default: ({ saving, saveDisabled }) => <button type="submit" disabled={saving || saveDisabled}>Save</button>,
}))
vi.mock('../orders/hooks/useUnsavedGuard.js', () => ({
    useUnsavedGuard: () => ({ confirmOpen: false }),
}))
vi.mock('./components/RepairFilesSection.jsx', () => ({ default: () => null }))
vi.mock('./components/RepairRequestDescription.jsx', () => ({
    default: ({ form, onChange }) => {
        currentForm = form
        changeDescription = (value) => onChange('description')({ target: { value } })
        return null
    },
}))
vi.mock('./utils/repair.queries.js', () => ({
    useGetRepairRequest: (_id, { enabled }) => ({ data: enabled ? request : undefined, isPending: false }),
    useGetRepairCompanies: () => ({ data: companies }),
    useCreateRepairRequest: () => ({ mutateAsync: createRequest, isPending: false }),
    useUpdateRepairRequest: () => ({ mutateAsync: updateRequest, isPending: false }),
}))
vi.mock('../customers/utils/customers.queries.js', () => ({
    useGetCustomers: () => ({ data: customers }),
    useGetCustomerObjects: (customerId) => ({ data: objects.filter((object) => object.customer === customerId) }),
    useGetCustomerContracts: (customerId) => ({
        data: contracts.filter((contract) => contract.customer === customerId),
        isLoading: false,
        isError: false,
    }),
}))
vi.mock('./utils/repair.parts.queries.js', () => ({
    useGetSpareParts: () => ({ data: [PART] }),
    useCreateSparePart: () => ({ isPending: false }),
}))
vi.mock('./utils/repair.services.queries.js', () => ({
    useGetRepairServices: () => ({ data: [SERVICE, ZERO_SERVICE] }),
    useCreateRepairService: () => ({ isPending: false }),
}))
vi.mock('./utils/repair.files.queries.js', () => {
    const mutation = { isPending: false }
    return {
        useGetRepairFiles: () => ({ data: { request_files: [], closing_files: [] }, isLoading: false }),
        useUploadRequestFile: () => mutation,
        useDeleteRequestFile: () => mutation,
        useUploadClosingFile: () => mutation,
        useDeleteClosingFile: () => mutation,
    }
})

const CUSTOMER = { id: 3, name: 'Saved customer' }
const ACTIVE_COMPANY = { id: 8, name: 'Active repair company' }
const ACTIVE_OBJECT = { id: 10, name: 'Active construction object', customer: 3 }
const ARCHIVED_OBJECT = {
    id: 9,
    name: 'Archived construction object',
    address: 'Historical object address',
    customer: 3,
    customer_name: CUSTOMER.name,
}
const COMPANY_LABEL = 'Ремонтирующая компания № 7'
const ACTIVE_CONTRACT = { id: 71, customer: 3, contract_number: '71/26', contract_date: '2026-11-01', is_active: true }
const CONTRACT_LABEL = '№ 71/26 от 01.11.2026 · Действующий'
const SERVICE = { id: 18, name: 'Диагностика электрооборудования' }
const ZERO_SERVICE = { id: 11, name: 'Осмотр' }
const PART = { id: 27, name: 'Выключатель' }
let container
let root
let request
let companies
let customers
let objects
let contracts
let createRequest
let updateRequest
let currentForm
let changeDescription

const renderForm = async ({ create = false } = {}) => {
    await act(async () => root.render(
        <MemoryRouter initialEntries={[create ? '/repair/requests/create' : '/repair/requests/42']}>
            <Routes>
                <Route path="/repair/requests/create" element={<RepairRequestFormPage />} />
                <Route path="/repair/requests/:id" element={<RepairRequestFormPage />} />
            </Routes>
        </MemoryRouter>,
    ))
}
const input = (name) => {
    const label = {
        company: 'Ремонтирующая компания',
        customer: 'Контрагент',
        object: 'Объект',
        contract: 'Договор аренды (необязательно)',
        service: 'Услуга',
        part: 'Запчасть',
    }[name]
    const autocomplete = [...container.querySelectorAll('.MuiAutocomplete-root')]
        .find((element) => element.querySelector('label')?.textContent === label)
    return autocomplete?.querySelector('input[role="combobox"]') ?? null
}
const openSelect = async (name) => {
    const field = input(name)
    expect(field).not.toBeNull()
    await act(async () => {
        field.focus()
        field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    })
    return [...document.querySelectorAll('[role="option"]')]
}
const select = async (name, label) => {
    const option = (await openSelect(name)).find((element) => element.textContent === label)
    expect(option).toBeDefined()
    await act(async () => option.click())
}
const selectMenuOption = async (id, label) => {
    const field = container.querySelector(`#${id}`)
    expect(field).not.toBeNull()
    await act(async () => field.dispatchEvent(new MouseEvent('mousedown', { button: 0, bubbles: true })))
    const option = [...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === label)
    expect(option).toBeDefined()
    await act(async () => option.click())
}
const setInput = async (input, value) => {
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
}
const fields = (label) => [...container.querySelectorAll('input')]
    .filter((field) => field.labels?.[0]?.textContent.startsWith(label))
const quantities = () => fields('Кол-во')
const prices = () => fields('Цена')
const amounts = () => fields('К перевыставлению, ₽')
const setRebilling = async (index) => {
    await act(async () => fields('Перевыставить')[index].click())
}
const clear = async (name) => {
    const button = input(name).closest('.MuiAutocomplete-root').querySelector('button[aria-label="Clear"]')
    expect(button).not.toBeNull()
    await act(async () => button.click())
}
const editDescription = async (value = 'Description-only change') => {
    await act(async () => changeDescription(value))
}
const submit = async () => {
    const button = [...container.querySelectorAll('button')].find((element) => element.textContent === 'Save')
    expect(button.disabled).toBe(false)
    await act(async () => button.click())
}
const updatePayload = () => {
    expect(updateRequest).toHaveBeenCalledTimes(1)
    expect(updateRequest.mock.calls[0][0].id).toBe('42')
    expect(navigate).toHaveBeenCalledWith('/repair/requests')
    return updateRequest.mock.calls[0][0].payload
}

beforeEach(() => {
    navigate.mockReset()
    updateRequest = vi.fn().mockResolvedValue({ id: 42 })
    createRequest = vi.fn().mockResolvedValue({ id: 43 })
    request = {
        id: 42,
        request_date: '2026-11-17',
        closing_date: null,
        status: 'open',
        location: 'site',
        logistics_type: null,
        repair_company: 7,
        construction_object: { ...ARCHIVED_OBJECT },
        description: 'Original description',
        inspection_description: '',
        closing_description: '',
        specifications: [],
    }
    companies = [ACTIVE_COMPANY]
    customers = [CUSTOMER]
    objects = [ACTIVE_OBJECT]
    contracts = [ACTIVE_CONTRACT]
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
        x: 0, y: 0, top: 0, left: 0, right: 200, bottom: 36, width: 200, height: 36,
        toJSON: () => ({}),
    })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
})

it('loads the repair request number, limits its length and saves a cleared value as null', async () => {
    request.request_number = '001-А/7'
    await renderForm()
    const [number] = fields('З/Н №')
    expect(number.value).toBe('001-А/7')
    expect(number.maxLength).toBe(20)

    await setInput(number, '')
    await submit()
    expect(updatePayload().request_number).toBeNull()
})

describe('repair edits with historical company and object relations', () => {
    it('shows saved historical labels alongside active choices, including a missing customer', async () => {
        customers = []
        await renderForm()

        expect(input('company').value).toBe(COMPANY_LABEL)
        expect(input('object').value).toBe(ARCHIVED_OBJECT.name)
        expect(input('customer').value).toBe(CUSTOMER.name)
        expect((await openSelect('company')).map((option) => option.textContent).sort())
            .toEqual([COMPANY_LABEL, ACTIVE_COMPANY.name].sort())
    })

    it('saves a description-only edit without resending the archived company or object', async () => {
        await renderForm()
        await editDescription()
        await submit()

        const payload = updatePayload()
        expect(payload.description).toBe('Description-only change')
        expect(payload).not.toHaveProperty('repair_company')
        expect(payload).not.toHaveProperty('construction_object')
        expect(request.repair_company).toBe(7)
        expect(request.construction_object).toEqual(ARCHIVED_OBJECT)
    })

    it('includes an explicitly selected active company and omits the unchanged object', async () => {
        await renderForm()
        await select('company', ACTIVE_COMPANY.name)
        await submit()

        const payload = updatePayload()
        expect(payload.repair_company).toBe(8)
        expect(payload).not.toHaveProperty('construction_object')
    })

    it('includes an explicitly selected active object and omits the unchanged company', async () => {
        await renderForm()
        await select('object', ACTIVE_OBJECT.name)
        await select('contract', CONTRACT_LABEL)
        await submit()

        const payload = updatePayload()
        expect(payload.construction_object).toBe(10)
        expect(payload.rental_contract).toBe('71')
        expect(payload).not.toHaveProperty('repair_company')
    })

    it('sends an explicit company clear instead of restoring the archived company', async () => {
        await renderForm()
        await clear('company')
        await submit()

        const payload = updatePayload()
        expect(payload).toHaveProperty('repair_company')
        expect([null, '']).toContain(payload.repair_company)
        expect(payload).not.toHaveProperty('construction_object')
    })

    it('sends an explicit null after clearing an existing rental contract', async () => {
        request = { ...request, rental_contract: ACTIVE_CONTRACT.id }
        await renderForm()
        await clear('contract')
        await submit()

        expect(updatePayload()).toMatchObject({ rental_contract: null })
    })

    it('blocks saving a site repair after clearing its required construction object', async () => {
        await renderForm()
        await clear('object')
        await submit()

        expect(updateRequest).not.toHaveBeenCalled()
        expect(container.textContent).toContain('Выберите объект ремонта.')
    })

    it('leaves the rental contract blank on create even when the customer has an active contract', async () => {
        await renderForm({ create: true })
        await select('company', ACTIVE_COMPANY.name)
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)
        expect(input('contract').value).toBe('')
        await submit()

        expect(updateRequest).not.toHaveBeenCalled()
        expect(createRequest).toHaveBeenCalledTimes(1)
        expect(createRequest.mock.calls[0][0]).toMatchObject({
            repair_company: 8,
            construction_object: 10,
            rental_contract: null,
        })
        expect(navigate).toHaveBeenCalledWith('/repair/requests')
    })

    it('preserves explicit choices and the unsaved draft through resource and request refreshes', async () => {
        await renderForm()
        await select('company', ACTIVE_COMPANY.name)
        await select('object', ACTIVE_OBJECT.name)
        await select('contract', CONTRACT_LABEL)
        await editDescription('Unsaved description')
        companies = [{ ...ACTIVE_COMPANY, name: 'Refreshed company label' }]
        objects = [{ ...ACTIVE_OBJECT, name: 'Refreshed object label' }]
        request = { ...request, description: 'Background server description' }

        await renderForm()

        expect(currentForm.description).toBe('Unsaved description')
        expect(currentForm.repair_company).toBe(8)
        expect(currentForm.construction_object).toBe(10)
        expect(input('company').value).toBe('Refreshed company label')
        expect(input('object').value).toBe('Refreshed object label')
        await submit()
        expect(updatePayload()).toMatchObject({
            description: 'Unsaved description',
            repair_company: 8,
            construction_object: 10,
            rental_contract: '71',
        })
    })
})

describe('repair location and logistics', () => {
    it.each([
        ['Ремонт', null],
        ['Доставка', 'delivery'],
        ['Вывоз', 'pickup'],
        ['Замена', 'replacement'],
    ])('creates %s on site with a manually selected rental contract', async (operation, logisticsType) => {
        await renderForm({ create: true })
        await selectMenuOption('repair-logistics-type', operation)
        await select('company', ACTIVE_COMPANY.name)
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)
        await select('contract', CONTRACT_LABEL)
        await submit()

        expect(createRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            location: 'site',
            logistics_type: logisticsType,
            repair_company: 8,
            construction_object: 10,
            rental_contract: '71',
            is_after_return: false,
        }))
        expect(createRequest.mock.calls[0][0]).not.toHaveProperty('request_type')
    })

    it('clears delivery and rental relations when switching to workshop maintenance', async () => {
        await renderForm({ create: true })
        await selectMenuOption('repair-logistics-type', 'Доставка')
        await select('company', ACTIVE_COMPANY.name)
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)
        await select('contract', CONTRACT_LABEL)
        await selectMenuOption('repair-location', 'В мастерской')
        expect(container.querySelector('#repair-logistics-type')).toBeNull()
        expect(input('object')).toBeNull()
        expect(input('contract')).toBeNull()
        await submit()

        expect(createRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            location: 'workshop',
            logistics_type: null,
            construction_object: null,
            rental_contract: null,
            is_after_return: false,
        }))
    })

    it('keeps workshop after-return behavior when switching from a pickup', async () => {
        await renderForm({ create: true })
        await selectMenuOption('repair-logistics-type', 'Вывоз')
        await select('company', ACTIVE_COMPANY.name)
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)
        await select('contract', CONTRACT_LABEL)
        await selectMenuOption('repair-location', 'В мастерской')
        const afterReturn = container.querySelector('input[type="checkbox"]')
        await act(async () => afterReturn.click())
        expect(input('object').value).toBe(ACTIVE_OBJECT.name)
        expect(input('contract').value).toBe(CONTRACT_LABEL)

        await selectMenuOption('repair-location', 'На объекте')
        expect(container.querySelector('#repair-logistics-type').textContent).toBe('Ремонт')
        expect(container.querySelector('input[type="checkbox"]')).toBeNull()

        await selectMenuOption('repair-location', 'В мастерской')
        await act(async () => container.querySelector('input[type="checkbox"]').click())
        await submit()

        expect(createRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            location: 'workshop',
            logistics_type: null,
            construction_object: 10,
            rental_contract: '71',
            is_after_return: true,
        }))
    })

    it('requires a company and object for Replacement and saves without a contract', async () => {
        contracts = []
        await renderForm({ create: true })
        await selectMenuOption('repair-logistics-type', 'Замена')
        await submit()
        expect(container.textContent).toContain('Выберите ремонтирующую компанию.')
        await select('company', ACTIVE_COMPANY.name)
        await submit()
        expect(container.textContent).toContain('Выберите объект ремонта.')
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)
        await submit()
        expect(createRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            logistics_type: 'replacement',
            repair_company: ACTIVE_COMPANY.id,
            construction_object: ACTIVE_OBJECT.id,
            rental_contract: null,
        }))
    })

    it('clears a pickup contract when switching to another customer', async () => {
        const otherCustomer = { id: 21, name: 'Other customer' }
        const otherObject = { id: 22, customer: 21, name: 'Other construction object' }
        customers.push(otherCustomer)
        objects.push(otherObject)
        contracts.push({ ...ACTIVE_CONTRACT, id: 72, customer: otherCustomer.id, contract_number: '72/26' })
        await renderForm({ create: true })
        await selectMenuOption('repair-logistics-type', 'Вывоз')
        await select('company', ACTIVE_COMPANY.name)
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)
        await select('contract', CONTRACT_LABEL)
        await select('customer', otherCustomer.name)
        await select('object', otherObject.name)
        expect(input('contract').value).toBe('')
        await submit()
        expect(createRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            construction_object: otherObject.id,
            rental_contract: null,
        }))
    })

    it('converts a contractless site repair to pickup', async () => {
        await renderForm()
        await select('company', ACTIVE_COMPANY.name)
        await selectMenuOption('repair-logistics-type', 'Вывоз')
        await submit()

        const payload = updatePayload()
        expect(payload).toMatchObject({ logistics_type: 'pickup', repair_company: ACTIVE_COMPANY.id })
        expect(payload).not.toHaveProperty('rental_contract')
    })

    it('opens a saved Replacement and can change it after a reimbursement agreement exists', async () => {
        request = {
            ...request,
            logistics_type: 'replacement',
            repair_company: ACTIVE_COMPANY.id,
            construction_object: ACTIVE_OBJECT,
            rental_contract: ACTIVE_CONTRACT.id,
            agreement_number: 14,
            agreement_date: '2026-11-18',
            agreement_claimant: 23,
        }
        await renderForm()

        expect(container.querySelector('#repair-logistics-type').textContent).toBe('Замена')
        await selectMenuOption('repair-logistics-type', 'Вывоз')
        await submit()
        const payload = updatePayload()
        expect(payload).toMatchObject({ location: 'site', logistics_type: 'pickup', is_after_return: false })
        expect(payload).not.toHaveProperty('agreement_number')
        expect(payload).not.toHaveProperty('specifications')
    })

    it('creates one Replacement with a service and a part with separate reimbursement amounts', { timeout: 15000 }, async () => {
        await renderForm({ create: true })
        await selectMenuOption('repair-logistics-type', 'Замена')
        await select('company', ACTIVE_COMPANY.name)
        await select('customer', CUSTOMER.name)
        await select('object', ACTIVE_OBJECT.name)

        const addButtons = [...container.querySelectorAll('[aria-label="Добавить"] button')]
        expect(addButtons).toHaveLength(2)
        await act(async () => addButtons[0].click())
        await act(async () => addButtons[1].click())
        await select('service', SERVICE.name)
        await select('part', PART.name)
        await setInput(quantities()[0], '2,')
        expect(quantities()[0].value).toBe('2,')
        await setInput(quantities()[0], '2,75')
        await setInput(prices()[0], '1000')
        await setInput(quantities()[1], '2')
        await setInput(prices()[1], '100')
        await setRebilling(0)
        await setRebilling(1)
        expect(amounts()[0].value).toBe('2\u00a0750,00')
        await setInput(amounts()[1], '150,50')
        const summary = container.textContent.replace(/\s/g, ' ')
        expect(summary).toContain('Итого услуги:2 750,00 руб.')
        expect(summary).toContain('Наши расходы: 2 950,00 руб.')
        expect(summary).toContain('К перевыставлению: 2 900,50 руб.')
        await submit()

        expect(createRequest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            logistics_type: 'replacement',
            specifications: [
                { service: SERVICE.id, part: null, quantity: '2.75', price_per_item: '1000', is_rebillable: true, rebill_amount: '2750.00' },
                { service: null, part: PART.id, quantity: '2', price_per_item: '100', is_rebillable: true, rebill_amount: '150.50' },
            ],
        }))
    })
})

describe('repair specifications with decimal quantities', () => {
    beforeEach(() => {
        request = {
            ...request,
            logistics_type: 'delivery',
            repair_company: ACTIVE_COMPANY.id,
            construction_object: ACTIVE_OBJECT,
            rental_contract: ACTIVE_CONTRACT.id,
            rental_contract_number: ACTIVE_CONTRACT.contract_number,
            rental_contract_date: ACTIVE_CONTRACT.contract_date,
            specifications: [
                { id: 77, service: SERVICE, part: null, quantity: '0.50', price_per_item: '0.20', is_rebillable: true, rebill_amount: '0.06' },
                { id: 78, service: ZERO_SERVICE, part: null, quantity: '0.00', price_per_item: '8.00', is_rebillable: false, rebill_amount: '0.00' },
                { id: 79, service: null, part: PART, quantity: '1.25', price_per_item: '0.08', is_rebillable: false, rebill_amount: '0.00' },
            ],
        }
    })

    it('renders exact saved decimal strings, prices and transport mode and leaves specification IDs intact for unrelated edits', async () => {
        await renderForm()

        expect(container.querySelector('#repair-logistics-type').textContent).toBe('Доставка')
        expect(input('service').value).toBe(SERVICE.name)
        expect(input('part').value).toBe(PART.name)
        expect(quantities().map((field) => field.value)).toEqual(['0.50', '0.00', '1.25'])
        expect(amounts().map((field) => field.value)).toEqual(['0,06', '0,00', '0,00'])
        expect(container.textContent).toContain('Наши расходы: 0,20 руб.')
        expect(container.textContent).toContain('К перевыставлению: 0,06 руб.')

        await editDescription()
        await submit()
        const payload = updatePayload()
        expect(payload).toMatchObject({ location: 'site', logistics_type: 'delivery', is_after_return: false })
        expect(payload).not.toHaveProperty('specifications')
    })

    it('accepts comma decimals and zero while preserving service and part pricing and rebilling', async () => {
        await renderForm()
        await setInput(quantities()[0], '1,50')
        await setInput(quantities()[1], '0')
        await selectMenuOption('repair-logistics-type', 'Вывоз')
        expect(container.textContent).toContain('Наши расходы: 0,40 руб.')
        expect(container.textContent).toContain('К перевыставлению: 0,06 руб.')
        await submit()

        const payload = updatePayload()
        expect(payload).toMatchObject({
            logistics_type: 'pickup',
            specifications: [
                { id: 77, quantity: '1.5' },
                { id: 78, quantity: '0' },
                { id: 79 },
            ],
        })
        expect(payload.specifications[2]).not.toHaveProperty('quantity')
        expect(payload.specifications[2]).not.toHaveProperty('price_per_item')
    })

    it.each([['service', 0], ['part', 2]])('autofills, edits, clears and reinitializes %s reimbursement', { timeout: 10000 }, async (_label, index) => {
        await renderForm()
        if (!amounts()[index].disabled) await setRebilling(index)
        expect(amounts()[index].disabled).toBe(true)
        expect(amounts()[index].value).toBe('0,00')

        await setRebilling(index)
        expect(amounts()[index].value).toBe('0,10')
        await setInput(amounts()[index], '27,35')
        await setInput(quantities()[index], '2')
        await setInput(prices()[index], '1,20')
        expect(amounts()[index].value).toBe('27,35')
        expect(container.textContent).toContain('Наши расходы: 2,50 руб.')
        expect(container.textContent).toContain(`К перевыставлению: ${index === 0 ? '27,35' : '27,41'} руб.`)

        await setRebilling(index)
        expect(amounts()[index].disabled).toBe(true)
        expect(amounts()[index].value).toBe('0,00')
        await setRebilling(index)
        expect(amounts()[index].value).toBe('2,40')
        await setInput(amounts()[index], '0,00')
        expect(amounts()[index].value).toBe('0,00')
        await submit()
        expect(updatePayload().specifications[index]).toMatchObject({ is_rebillable: true, rebill_amount: '0.00' })
    })

    it('preserves edited reimbursement and omits untouched reimbursement after a refetch', async () => {
        await renderForm()
        await setInput(amounts()[0], '0,13')
        await editDescription()
        request = {
            ...request,
            specifications: request.specifications.map((item) => {
                if (item.id === 77) return { ...item, rebill_amount: '0.08' }
                if (item.id === 79) return { ...item, is_rebillable: true, rebill_amount: '0.50' }
                return item
            }),
        }
        await renderForm()

        expect(amounts()[0].value).toBe('0,13')
        await submit()
        const [service, , part] = updatePayload().specifications
        expect(service).toMatchObject({ id: 77, is_rebillable: true, rebill_amount: '0.13' })
        expect(part).toEqual({ id: 79 })
    })

    it('submits a re-added catalog service as a new row on edit', { timeout: 10000 }, async () => {
        request.specifications = [request.specifications[0]]
        await renderForm()
        await act(async () => container.querySelector('[aria-label="Удалить"] button').click())
        await act(async () => container.querySelector('[aria-label="Добавить"] button').click())
        await select('service', SERVICE.name)
        await setInput(quantities()[0], '1')
        await setInput(prices()[0], '20')
        await submit()

        expect(updatePayload().specifications).toEqual([
            { id: null, service: SERVICE.id, part: null, quantity: '1', price_per_item: '20', is_rebillable: false, rebill_amount: '0.00' },
        ])
    })

    it('can change reimbursement on a historical line with fractional service quantity and no unit price', async () => {
        request.specifications[0] = { ...request.specifications[0], quantity: '1.25', price_per_item: null }
        await renderForm()
        expect(quantities()[0].value).toBe('1.25')
        expect(prices()[0].value).toBe('')
        await setInput(amounts()[0], '200,00')
        await submit()

        expect(updatePayload().specifications[0]).toEqual({
            id: 77, is_rebillable: true, rebill_amount: '200.00',
        })
    })

    it.each(['-0,01', '0,001'])('rejects invalid reimbursement %j without rounding or saving', async (value) => {
        await renderForm()
        await setInput(amounts()[0], value)
        await submit()

        expect(amounts()[0].value).toBe(value)
        expect(container.textContent).toContain('Укажите неотрицательную сумму с точностью до двух знаков после запятой.')
        expect(updateRequest).not.toHaveBeenCalled()
    })

    it('clears reimbursement when switching to workshop maintenance', async () => {
        await renderForm()
        await selectMenuOption('repair-location', 'В мастерской')
        expect(amounts()[0].disabled).toBe(true)
        expect(amounts()[0].value).toBe('0,00')
        await submit()

        expect(updatePayload()).toMatchObject({
            location: 'workshop',
            logistics_type: null,
            specifications: [
                { id: 77, is_rebillable: false, rebill_amount: '0.00' },
                { id: 78 },
                { id: 79 },
            ],
        })
    })

    it.each([
        ['2.75', '2.75'],
        ['2,7500', '2.75'],
        ['0,51', '0.51'],
        ['0.01', '0.01'],
        ['99999999.99', '99999999.99'],
    ])('resaves service quantity %s with a manual reimbursement', async (value, normalized) => {
        await renderForm()
        await setInput(amounts()[0], '27,35')
        await setInput(quantities()[0], value)
        await submit()
        expect(updatePayload().specifications[0]).toEqual({
            id: 77, quantity: normalized, is_rebillable: true, rebill_amount: '27.35',
        })
    })

    it('rounds fractional service expenses and initial reimbursement to even cents', async () => {
        request.specifications = [request.specifications[1]]
        await renderForm()
        await setInput(quantities()[0], '2.75')
        await setInput(prices()[0], '0,06')
        await setRebilling(0)
        expect(amounts()[0].value).toBe('0,16')
        expect(container.textContent).toContain('Наши расходы: 0,16 руб.')
    })

    it.each(['-0.01', '0,511', '2.751', '100000000', 'NaN', 'Infinity', ''])('rejects invalid service quantity %j without rounding or saving', async (value) => {
        await renderForm()
        await setInput(quantities()[0], value)
        await submit()

        expect(quantities()[0].value).toBe(value)
        expect(container.textContent).toContain('Укажите количество от 0 с шагом 0,01.')
        expect(updateRequest).not.toHaveBeenCalled()
    })

    it('still requires each repair part quantity to be at least one', async () => {
        await renderForm()
        await setInput(quantities()[2], '0.50')
        await submit()

        expect(container.textContent).toContain('Количество должно быть не меньше 1')
        expect(updateRequest).not.toHaveBeenCalled()
    })
})
