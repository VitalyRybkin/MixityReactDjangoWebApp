import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import ClientFormPage from '../features/clients/ClientForm.jsx'
import { useCreateClient, useGetClient, useUpdateClient } from '../features/clients/utils/clients.queries.js'
import CustomerDialog from '../features/customers/CustomerDialog.jsx'
import { useCreateCustomer, useUpdateCustomer } from '../features/customers/utils/customers.queries.js'

vi.mock('../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('../features/clients/utils/clients.queries.js', () => ({
    useCreateClient: vi.fn(),
    useGetClient: vi.fn(),
    useUpdateClient: vi.fn(),
}))
vi.mock('../features/customers/utils/customers.queries.js', () => ({
    useCreateCustomer: vi.fn(),
    useUpdateCustomer: vi.fn(),
}))

const existing = {
    id: 7,
    name: 'Организация',
    address: 'Контактный адрес',
    legal_address: 'Санкт-Петербург, Невский пр., д. 10',
    inn: '0012345678',
    kpp: '0123A5001',
    bank_bik: '012345678',
    bank_account: '01234567890123456789',
    signer_name: 'Иванов Иван Иванович',
}

let container
let root
let create
let update

const requisites = () => document.querySelector('section[aria-label="Юридические и банковские реквизиты"]')
const field = (name) => requisites().querySelector(`input[name="${name}"]`)
const setInput = async (input, value) => {
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
}

const submit = () =>
    act(async () =>
        document.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })),
    )

const renderForm = async (kind, record) => {
    useGetClient.mockReturnValue({ data: record, isPending: false })
    await act(async () => {
        root.render(
            <MemoryRouter initialEntries={[record ? '/clients/7/edit' : '/clients/create']}>
                {kind === 'customer' ? (
                    <CustomerDialog open mode={record ? 'edit' : 'create'} initialData={record} />
                ) : (
                    <Routes>
                        <Route path="/clients/create" element={<ClientFormPage />} />
                        <Route path="/clients/:id/edit" element={<ClientFormPage />} />
                        <Route path="/clients" element={<div />} />
                    </Routes>
                )}
            </MemoryRouter>,
        )
    })
}

beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    create = vi.fn().mockResolvedValue(existing)
    update = vi.fn().mockResolvedValue(existing)
    const creation = { isPending: false, mutateAsync: create }
    const edit = { isPending: false, mutateAsync: update }
    useCreateClient.mockReturnValue(creation)
    useCreateCustomer.mockReturnValue(creation)
    useUpdateClient.mockReturnValue(edit)
    useUpdateCustomer.mockReturnValue(edit)
})

afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.clearAllMocks()
})

describe.each(['customer', 'client'])('%s legal requisites', (kind) => {
    it('can create an organization with blank requisites', async () => {
        await renderForm(kind)
        const inputs = [...requisites().querySelectorAll('input')]
        expect(inputs).toHaveLength(11)
        expect(inputs.every((input) => input.value === '' && input.type === 'text' && !input.required)).toBe(true)
        await setInput(document.querySelector('form input'), 'Новая организация')
        await submit()

        expect(create).toHaveBeenCalledExactlyOnceWith({
            name: 'Новая организация',
            organization: '',
            address: '',
            phone: '',
            email: '',
            ...Object.fromEntries(inputs.map(({ name }) => [name, ''])),
        })
    })

    it('initializes existing requisites and submits edits and explicit clears', async () => {
        await renderForm(kind, existing)
        expect(field('inn').value).toBe(existing.inn)
        expect(field('legal_address').value).toBe(existing.legal_address)
        expect(field('bank_bik').value).toBe(existing.bank_bik)
        expect(field('bank_account').value).toBe(existing.bank_account)
        expect(field('correspondent_account').value).toBe('')

        await setInput(field('bank_account'), '')
        await setInput(field('signer_authority'), 'Доверенность')
        await setInput(field('legal_address'), 'Москва, ул. Садовая, д. 5')
        await submit()

        expect(update).toHaveBeenCalledExactlyOnceWith({
            id: kind === 'customer' ? 7 : '7',
            payload: expect.objectContaining({
                address: existing.address,
                legal_address: 'Москва, ул. Садовая, д. 5',
                inn: existing.inn,
                kpp: existing.kpp,
                bank_bik: existing.bank_bik,
                bank_account: '',
                signer_name: existing.signer_name,
                signer_authority: 'Доверенность',
            }),
        })
    })

    it('explicitly clears legal_address without clearing the contact address', async () => {
        await renderForm(kind, existing)
        await setInput(field('legal_address'), '')
        await submit()

        expect(update).toHaveBeenCalledExactlyOnceWith({
            id: kind === 'customer' ? 7 : '7',
            payload: expect.objectContaining({
                address: existing.address,
                legal_address: '',
                inn: existing.inn,
            }),
        })
    })

    it('preserves the form when a requisites validation error is returned', async () => {
        const errorMessage = 'БИК: БИК должен содержать 9 цифр.'
        update.mockRejectedValue({ response: { data: { messages: [errorMessage] } } })
        await renderForm(kind, { id: 7, name: existing.name })
        await setInput(field('bank_bik'), '123')
        await submit()

        expect(document.querySelector('[role="alert"]').textContent).toContain(errorMessage)
        expect(field('bank_bik').value).toBe('123')
    })
})
