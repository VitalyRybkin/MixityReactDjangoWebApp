import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api from '../api.js'

import LegalRequisitesDetails from './LegalRequisitesDetails.jsx'
import ObjectDetailWithContactList from './ObjectDetailWithContactList.jsx'

const mocks = vi.hoisted(() => ({
    contactsProps: null,
    confirmProps: null,
    showSnackbar: vi.fn(),
}))

vi.mock('../api.js', () => ({ default: { get: vi.fn(), patch: vi.fn(), delete: vi.fn() } }))
vi.mock('../hooks/useSnackbar.js', () => ({
    default: () => ({ snack: { open: false }, showSnackbar: mocks.showSnackbar, closeSnackbar: vi.fn() }),
}))
vi.mock('./AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('./ContactCreateUpdate.jsx', () => ({ default: () => null }))
vi.mock('./ContactsList.jsx', () => ({
    default: (props) => {
        mocks.contactsProps = props
        return null
    },
}))
vi.mock('./ui/feedback/ConfirmDialog.jsx', () => ({
    default: (props) => {
        mocks.confirmProps = props
        return null
    },
}))
vi.mock('./ui/feedback/AppSnackbar.jsx', () => ({ default: () => null }))

const FIRST_PHONE = '+79990000001'
const SECOND_PHONE = '+79990000002'
const EXTRA_PHONE = '+79990000003'
const phones = (...numbers) => numbers.map((phoneNumber) => ({ phoneNumber }))
const apiError = (message) => ({ response: { data: { detail: message } } })

let container
let root
let queryClient
let serverContact
let entityRecord
let listCalls
let failListCall

const cloneContact = () => ({ ...serverContact, phoneNumbers: serverContact.phoneNumbers.map((phone) => ({ ...phone })) })
const settleQueries = () => act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
const waitForNotifications = (count) => vi.waitFor(() => expect(mocks.showSnackbar).toHaveBeenCalledTimes(count))

const renderDetail = async (detailProps = {}) => {
    await act(async () =>
        root.render(
            <MemoryRouter>
                <QueryClientProvider client={queryClient}>
                    <ObjectDetailWithContactList
                        id={5}
                        label="Заказчик"
                        editTo={(id) => `/customers/${id}/edit`}
                        entityUrl={(id) => `/api/customers/${id}/`}
                        contactsUrl={(id) => `/api/customers/${id}/contacts/`}
                        ownerType="customer"
                        ownerId={5}
                        fields={(entity) => [{ label: 'Название', value: entity.name }]}
                        {...detailProps}
                    />
                </QueryClientProvider>
            </MemoryRouter>,
        ),
    )
    await settleQueries()
    expect(mocks.contactsProps).not.toBeNull()
}

beforeEach(() => {
    vi.clearAllMocks()
    mocks.contactsProps = null
    mocks.confirmProps = null
    listCalls = 0
    failListCall = null
    entityRecord = { id: 5, name: 'Заказчик' }
    serverContact = { id: 11, firstName: 'Иван', lastName: 'Иванов', phoneNumbers: phones(FIRST_PHONE, SECOND_PHONE) }
    api.get.mockImplementation(async (url) => {
        if (url === '/api/customers/5/') return { data: entityRecord }
        if (url === '/api/contacts/11/') return { data: cloneContact() }
        if (url === '/api/customers/5/contacts/') {
            listCalls += 1
            if (listCalls === failListCall) throw apiError('Не удалось обновить контакты')
            return { data: [cloneContact()] }
        }
        throw new Error(`Unexpected GET ${url}`)
    })
    api.patch.mockImplementation(async (_url, payload) => {
        serverContact.phoneNumbers = payload.phoneNumbers.map((phone) => ({ ...phone }))
        return { data: cloneContact() }
    })
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    queryClient.clear()
    container.remove()
})

it('deletes a phone from fresh contact data and preserves concurrently added numbers', async () => {
    await renderDetail()
    serverContact.phoneNumbers.push({ phoneNumber: EXTRA_PHONE })

    await act(async () => {
        mocks.contactsProps.onDeletePhone(11, FIRST_PHONE)
        await waitForNotifications(1)
    })

    expect(api.patch).toHaveBeenCalledExactlyOnceWith('/api/contacts/11/', {
        phoneNumbers: phones(SECOND_PHONE, EXTRA_PHONE),
    })
    expect(mocks.showSnackbar).toHaveBeenCalledExactlyOnceWith('Телефон удалён', 'success')
    expect(mocks.contactsProps.isDeletingPhone(11, FIRST_PHONE)).toBe(false)
    expect(listCalls).toBe(2)
})

it('reports a failed phone update and still processes the next queued deletion', async () => {
    await renderDetail()
    api.patch.mockRejectedValueOnce(apiError('Не удалось сохранить контакт'))

    await act(async () => {
        mocks.contactsProps.onDeletePhone(11, FIRST_PHONE)
        mocks.contactsProps.onDeletePhone(11, SECOND_PHONE)
        await waitForNotifications(2)
    })

    expect(api.patch.mock.calls.map(([, payload]) => payload.phoneNumbers)).toEqual([
        phones(SECOND_PHONE),
        phones(FIRST_PHONE),
    ])
    expect(mocks.showSnackbar.mock.calls).toEqual([
        ['Не удалось сохранить контакт', 'error'],
        ['Телефон удалён', 'success'],
    ])
    expect(mocks.contactsProps.isDeletingPhone(11, FIRST_PHONE)).toBe(false)
    expect(mocks.contactsProps.isDeletingPhone(11, SECOND_PHONE)).toBe(false)
})

it('catches a real query-refetch rejection and continues the per-contact deletion queue', async () => {
    await renderDetail()
    serverContact.phoneNumbers.push({ phoneNumber: EXTRA_PHONE })
    failListCall = 2

    await act(async () => {
        mocks.contactsProps.onDeletePhone(11, FIRST_PHONE)
        mocks.contactsProps.onDeletePhone(11, SECOND_PHONE)
        await waitForNotifications(2)
    })
    await settleQueries()

    expect(api.patch.mock.calls.map(([, payload]) => payload.phoneNumbers)).toEqual([
        phones(SECOND_PHONE, EXTRA_PHONE),
        phones(EXTRA_PHONE),
    ])
    expect(mocks.showSnackbar.mock.calls).toEqual([
        ['Не удалось обновить контакты', 'error'],
        ['Телефон удалён', 'success'],
    ])
    expect(serverContact.phoneNumbers).toEqual(phones(EXTRA_PHONE))
    expect(mocks.contactsProps.isDeletingPhone(11, FIRST_PHONE)).toBe(false)
    expect(mocks.contactsProps.isDeletingPhone(11, SECOND_PHONE)).toBe(false)
    expect(listCalls).toBe(3)
})

it('keeps an already absent phone deletion idempotent', async () => {
    await renderDetail()
    serverContact.phoneNumbers = phones(SECOND_PHONE)

    await act(async () => {
        mocks.contactsProps.onDeletePhone(11, FIRST_PHONE)
        await waitForNotifications(1)
    })

    expect(api.patch).not.toHaveBeenCalled()
    expect(mocks.showSnackbar).toHaveBeenCalledExactlyOnceWith('Телефон удалён', 'success')
    expect(mocks.contactsProps.isDeletingPhone(11, FIRST_PHONE)).toBe(false)
})

it('preserves contact-delete errors and clears its busy state', async () => {
    await renderDetail()
    api.delete.mockRejectedValueOnce(apiError('Контакт занят'))
    await act(async () => mocks.contactsProps.onDelete(11))
    expect(mocks.confirmProps.open).toBe(true)

    await act(async () => mocks.confirmProps.onConfirm())

    expect(api.delete).toHaveBeenCalledExactlyOnceWith('/api/contacts/11/')
    expect(mocks.showSnackbar).toHaveBeenCalledExactlyOnceWith('Контакт занят', 'error')
    expect(mocks.contactsProps.isDeletingContact(11)).toBe(false)
    expect(mocks.confirmProps.open).toBe(false)
})

it('keeps entity editing unavailable when the caller has view permission only', async () => {
    const renderEditDialog = vi.fn()
    await renderDetail({ canEditEntity: false, renderEditDialog })

    expect(container.textContent).toContain('Заказчик')
    expect(container.querySelector('[data-testid="EditIcon"]')).toBeNull()
    expect(renderEditDialog).not.toHaveBeenCalled()
})

it('renders populated legal requisites in the right-hand aside alongside existing content', async () => {
    entityRecord = {
        id: 5,
        name: 'Заказчик',
        address: 'Контактный адрес',
        legal_address: 'Санкт-Петербург, Невский пр., д. 10',
        inn: '0012345678',
        bank_account: '00123456789012345678',
    }
    await renderDetail({
        renderAside: ({ entity }) => (
            <div data-testid="existing-aside">
                <span>Договоры аренды</span>
                <LegalRequisitesDetails record={entity} />
            </div>
        ),
    })

    const aside = container.querySelector('[data-testid="existing-aside"]')
    expect(aside).not.toBeNull()
    expect(aside.textContent).toContain('Договоры аренды')
    expect(aside.textContent).toContain('Юридические и банковские реквизиты')
    expect(aside.textContent).toContain('Юридический адрес')
    expect(aside.textContent).toContain(entityRecord.legal_address)
    expect(aside.textContent).toContain(entityRecord.inn)
    expect(aside.textContent).toContain(entityRecord.bank_account)
    expect(aside.querySelectorAll('.MuiTypography-h6').length).toBeGreaterThan(0)
    expect(aside.textContent).not.toContain('Реквизиты не заполнены')
    expect(aside.querySelector('input')).toBeNull()
})

it('shows a compact empty state instead of eleven blank requisites', async () => {
    await renderDetail({ renderAside: ({ entity }) => <LegalRequisitesDetails record={entity} /> })

    const section = container.querySelector('section[aria-label="Юридические и банковские реквизиты"]')
    expect(section).not.toBeNull()
    expect(section.textContent).toContain('—')
    expect(section.querySelector('.MuiTypography-h6')).not.toBeNull()
    expect(section.textContent).not.toContain('Расчётный счёт')
})

it('does not render legal requisites without an explicit details sidebar', async () => {
    await renderDetail()
    expect(container.textContent).not.toContain('Юридические и банковские реквизиты')
})
