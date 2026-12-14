import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'

import { QueryClient, QueryClientProvider, defaultScheduler, notifyManager } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import api from '../../api.js'
import RepairRequestFormPage from './RepairRequestForm.jsx'

vi.mock('../../api.js', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('./utils/repair.queries.js', () => ({
    repairRequestsKeys: { lists: () => ['repairRequests', 'list'] },
    useGetRepairRequest: (_id, { enabled }) => ({ data: enabled ? repairRequest : undefined, isPending: false }),
    useGetRepairCompanies: () => ({ data: [] }),
    useCreateRepairRequest: () => ({ mutateAsync: saveRequest, isPending: false }),
    useUpdateRepairRequest: () => ({ mutateAsync: saveRequest, isPending: false }),
}))
vi.mock('../customers/utils/customers.queries.js', () => ({
    useGetCustomers: () => ({ data: [] }),
    useGetCustomerObjects: () => ({ data: [] }),
    useGetCustomerContracts: () => ({ data: [] }),
}))
vi.mock('./utils/repair.services.queries.js', () => ({
    useGetRepairServices: () => ({ data: [] }),
    useCreateRepairService: () => ({ isPending: false }),
}))
vi.mock('./utils/repair.parts.queries.js', () => ({
    useGetSpareParts: () => ({ data: [] }),
    useCreateSparePart: () => ({ isPending: false }),
}))

const saveRequest = vi.fn()
const repairRequest = {
    id: 42, location: 'workshop', status: 'open', description: 'Original request',
    specifications: [
        { id: 1, service: { id: 8, name: 'Диагностика' }, quantity: '1.00', price_per_item: '100.00' },
        { id: 2, part: { id: 9, name: 'Кабель' }, quantity: '1.00', price_per_item: '20.00' },
    ],
}
const opening = { id: 10, file: '/media/repair_requests/opening.pdf', file_name: 'Первичный акт' }
const closing = { id: 20, file: '/api/repair/requests/42/closing_files/20/content/', file_name: 'Акт закрытия' }
let container
let root
let queryClient
let files

const deferred = () => {
    let resolve
    let reject
    const promise = new Promise((ok, fail) => {
        resolve = ok
        reject = fail
    })
    return { promise, resolve, reject }
}

const form = () => container.querySelector('form')
const save = () => form().querySelector('button[type="submit"]')
const cancel = () => [...form().querySelectorAll('button')].find((button) => button.textContent === 'Отмена')
const section = (kind) => [...form().querySelectorAll('fieldset')].find((fieldset) =>
    fieldset.querySelector('legend').textContent.startsWith(kind === 'opening' ? 'Открытие' : 'Выполнение'),
)
const fileInput = (kind) => section(kind).querySelector('input[type="file"]')
const fileName = (kind) => section(kind).querySelector('input[placeholder="Название файла"]')
const action = (scope, title) => scope.querySelector(`[aria-label="${title}"] button`)
const labeledInput = (label) => [...container.querySelectorAll('input, textarea')].find((input) =>
    [...(input.labels ?? [])].some((item) => item.textContent.startsWith(label)),
)

const setValue = async (input, value) => act(async () => {
    const prototype = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
    Object.getOwnPropertyDescriptor(prototype, 'value').set.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
})

const chooseFile = (kind) => {
    const input = fileInput(kind)
    Object.defineProperty(input, 'files', {
        configurable: true,
        value: [new File(['test PDF'], 'fixture.pdf', { type: 'application/pdf' })],
    })
    input.dispatchEvent(new Event('change', { bubbles: true }))
}

const renderForm = async (path = '/repair/requests/42') => {
    const router = createMemoryRouter([
        { path: '/repair/requests/create', element: <RepairRequestFormPage /> },
        { path: '/repair/requests/:id', element: <RepairRequestFormPage /> },
    ], { initialEntries: [path] })
    await act(async () => root.render(
        <QueryClientProvider client={queryClient}>
            <RouterProvider router={router} />
        </QueryClientProvider>,
    ))
}

beforeEach(() => {
    notifyManager.setScheduler(queueMicrotask)
    vi.resetAllMocks()
    files = { request_files: [opening], closing_files: [closing] }
    vi.mocked(api.get).mockImplementation(async () => ({ data: files }))
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    queryClient.clear()
    container.remove()
    notifyManager.setScheduler(defaultScheduler)
})

describe('repair form file mutation lock', () => {
    it('locks the whole form during closing deletion and keeps unsaved values on success', async () => {
        const deletion = deferred()
        vi.mocked(api.delete).mockReturnValue(deletion.promise)
        await renderForm()
        const description = labeledInput('Описание заявки')
        const quantity = labeledInput('Кол-во')
        await setValue(description, 'Keep this draft')
        await setValue(quantity, '3')
        await setValue(fileName('opening'), 'Pending upload name')
        expect(save().disabled).toBe(false)
        expect(cancel().disabled).toBe(false)

        const deleteClosing = action(section('closing'), 'Удалить')
        const deleteOpening = action(section('opening'), 'Удалить')
        await act(async () => {
            deleteClosing.click()
            deleteClosing.click()
            deleteOpening.click()
            chooseFile('opening')
            form().dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
        })

        expect(api.delete).toHaveBeenCalledExactlyOnceWith('/api/repair/requests/42/closing_files/20/')
        expect(api.post).not.toHaveBeenCalled()
        expect(saveRequest).not.toHaveBeenCalled()
        expect(form().getAttribute('aria-busy')).toBe('true')
        expect(save().disabled).toBe(true)
        expect(cancel().disabled).toBe(true)
        expect(description.disabled).toBe(true)
        expect(quantity.disabled).toBe(true)
        expect(labeledInput('Цена').disabled).toBe(true)
        expect(labeledInput('Дата открытия заявки').disabled).toBe(true)
        expect(container.querySelector('#repair-status').getAttribute('aria-disabled')).toBe('true')
        for (const kind of ['opening', 'closing']) {
            expect(fileInput(kind).disabled).toBe(true)
            expect(fileName(kind).disabled).toBe(true)
            expect(action(section(kind), 'Загрузить файл').disabled).toBe(true)
        }
        expect(deleteOpening.disabled).toBe(true)
        expect(action(section('closing'), 'Удаление...').querySelector('[role="progressbar"]')).not.toBeNull()
        const specificationButtons = [...container.querySelectorAll('[aria-label="Добавить"] button, [aria-label="Удалить"] button')]
            .filter((button) => !form().contains(button))
        expect(specificationButtons).toHaveLength(4)
        expect(specificationButtons.every((button) => button.disabled)).toBe(true)

        files = { ...files, closing_files: [] }
        await act(async () => deletion.resolve({ data: null }))
        expect(form().getAttribute('aria-busy')).toBe('false')
        expect(save().disabled).toBe(false)
        expect(cancel().disabled).toBe(false)
        expect(description.value).toBe('Keep this draft')
        expect(quantity.value).toBe('3')
        expect(description.disabled).toBe(false)
        expect(quantity.disabled).toBe(false)
        expect(fileName('opening').value).toBe('Pending upload name')
        expect(action(section('opening'), 'Загрузить файл').disabled).toBe(false)
        expect(action(section('opening'), 'Удалить').disabled).toBe(false)
        expect(specificationButtons.every((button) => !button.disabled)).toBe(true)
        expect(labeledInput('Описание при закрытии').disabled).toBe(true)
        expect(labeledInput('Перевыставить').disabled).toBe(true)
        expect(labeledInput('К перевыставлению, ₽').disabled).toBe(true)
    })

    it.each([
        ['opening', 'upload', true],
        ['closing', 'upload', false],
        ['opening', 'delete', false],
    ])('locks the form for %s file %s and restores it when the operation settles', async (kind, operation, success) => {
        const pending = deferred()
        const upload = operation === 'upload'
        const mutation = upload ? api.post : api.delete
        vi.mocked(mutation).mockReturnValue(pending.promise)
        await renderForm()
        if (upload) await setValue(fileName(kind), 'Document to upload')
        await act(async () => {
            if (upload) {
                chooseFile(kind)
                chooseFile(kind)
                const other = kind === 'opening' ? 'closing' : 'opening'
                action(section(other), 'Удалить').click()
            } else {
                action(section(kind), 'Удалить').click()
            }
        })
        expect(mutation).toHaveBeenCalledOnce()
        if (upload) expect(api.delete).not.toHaveBeenCalled()
        expect(cancel().disabled).toBe(true)
        expect(fileInput('opening').disabled).toBe(true)
        expect(fileInput('closing').disabled).toBe(true)
        expect(labeledInput('Описание заявки').disabled).toBe(true)
        const activeTitle = upload ? 'Загрузка файла...' : 'Удаление...'
        expect(action(section(kind), activeTitle).querySelector('[role="progressbar"]')).not.toBeNull()

        await act(async () => {
            if (success) pending.resolve({ data: { id: 30 } })
            else pending.reject({ response: { status: 403, data: { detail: 'Недостаточно прав' } } })
        })
        expect(mutation).toHaveBeenCalledOnce()
        expect(cancel().disabled).toBe(false)
        expect(save().disabled).toBe(true)
        expect(fileInput('opening').disabled).toBe(false)
        expect(fileInput('closing').disabled).toBe(false)
        expect(labeledInput('Описание заявки').disabled).toBe(false)
        expect(labeledInput('Описание при закрытии').disabled).toBe(true)
        expect(action(section(kind), 'Загрузить файл').disabled).toBe(!(upload && !success))
        if (!success) {
            expect(document.body.textContent).toContain('Недостаточно прав')
            expect(action(section(kind), 'Удалить').disabled).toBe(false)
            if (upload) expect(fileName(kind).value).toBe('Document to upload')
        }
    })

    it('keeps unsaved requests from starting a file upload', async () => {
        await renderForm('/repair/requests/create')
        for (const kind of ['opening', 'closing']) {
            expect(fileInput(kind).disabled).toBe(true)
            expect(action(section(kind), 'Загрузить файл').disabled).toBe(true)
            await act(async () => chooseFile(kind))
        }
        expect(api.post).not.toHaveBeenCalled()
    })
})
