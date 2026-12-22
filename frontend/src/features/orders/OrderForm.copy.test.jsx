import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'

import { QueryClient, QueryClientProvider, defaultScheduler, notifyManager } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import api from '../../api.js'

import OrderFormPage from './OrderForm.jsx'
import { orderKeys } from './utils/orders.queries.js'

vi.mock('../../api.js', async (importOriginal) => ({
    ...(await importOriginal()),
    default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}))
vi.mock('../../components/AppBreadcrumbs.jsx', () => ({ default: () => null }))
vi.mock('@mui/x-date-pickers', () => ({ TimePicker: () => null }))
vi.mock('./components/OrderDeliveryDetail.jsx', () => ({ default: () => null }))

const supplier = { id: 1, name: 'Поставщик А' }
const site = { id: 3, name: 'Стройплощадка' }
const customer = {
    id: 2,
    name: 'Заказчик А',
    customer_objects: [site],
    contacts: [
        { id: 4, firstName: 'Мария' },
        { id: 5, firstName: 'Дмитрий' },
    ],
}
const warehouse = { id: 6, name: 'Склад А' }
const powder = { id: 7, name: 'Порошок', product_unit: { unit: { is_weight_based: true } } }
const bags = { id: 8, name: 'Мешки', is_piece_based: true, product_unit: { value: 25 } }
const pack = { id: 9, name: 'Поддон' }
const resources = {
    clients: [supplier],
    customers: [customer],
    warehouses: [warehouse],
    products: [powder, bags],
    pack_types: [pack],
}
const original = {
    id: 42,
    client: supplier,
    customer: { id: 2 },
    customer_object: site,
    contacts: [4, 5],
    warehouse,
    status: 'completed',
    order_date: '2021-01-01',
    delivery_date: '2021-01-02',
    delivery_from: '09:30:00',
    delivery_to: '12:00:00',
    samples: true,
    description: 'Старая заявка',
    user: 88,
    created_at: '2021-01-01T10:00:00Z',
    upd_pdf: '/old.pdf',
    confirmed_passport_ids: [90],
    order_delivery: {
        id: 33,
        carrier: 20,
        driver: 21,
        truck: 22,
        delivery_cost: 55,
        delivery_compensation: 20,
        demurrage: 7,
    },
    order_products: [
        {
            id: 41,
            product: powder,
            weight_quantity: '2.30',
            piece_based_quantity: null,
            pack_type: pack,
            price_at_sale: '999.00',
            price_at_purchase: '990.00',
            quality_passport: 90,
            new_quality_passport: { number: 87 },
        },
        {
            id: 43,
            product: bags,
            piece_based_quantity: 4,
            weight_quantity: null,
            price_at_sale: '77',
            price_at_purchase: '33',
        },
    ],
}
const detail = '/api/orders/42/'
const directories = '/api/orders/resources/'
const sales = '/api/orders/construction_objects/3/prices/'
const purchases = '/api/stocks/6/prices/'
const passportState = '/api/catalog/quality-passports/state/'
let responses
let root
let container
let client
let router

const renderForm = async (path = '/orders/create?copyFrom=42') => {
    router = createMemoryRouter(
        [
            { path: '/', element: <div>Orders</div> },
            { path: '/orders/create', element: <OrderFormPage /> },
            { path: '/orders/:id/edit', element: <OrderFormPage /> },
        ],
        { initialEntries: ['/?status=completed', path] },
    )
    await act(async () =>
        root.render(
            <QueryClientProvider client={client}>
                <RouterProvider router={router} />
            </QueryClientProvider>,
        ),
    )
}

const inputs = (label) =>
    [...container.querySelectorAll('input')].filter((input) =>
        [...input.labels].some((item) => item.textContent.startsWith(label)),
    )
const save = () => container.querySelector('button[type="submit"]')
const button = (text) => [...document.querySelectorAll('button')].find((item) => item.textContent === text)
const click = async (element) => act(async () => element.click())
const submit = async () =>
    act(async () => {
        container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
const setValue = async (input, value) =>
    act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
        input.dispatchEvent(new Event('input', { bubbles: true }))
    })
const expectNoWrites = () => {
    expect(api.post).not.toHaveBeenCalled()
    expect(api.patch).not.toHaveBeenCalled()
    expect(api.delete).not.toHaveBeenCalled()
}

beforeEach(() => {
    notifyManager.setScheduler(queueMicrotask)
    vi.resetAllMocks()
    responses = {
        [detail]: structuredClone(original),
        [directories]: resources,
        [sales]: [
            { product: powder, sale_price: '100.00' },
            { product: bags, sale_price: '20.00' },
        ],
        [purchases]: [
            { product: powder, purchase_price: '50.00' },
            { product: bags, purchase_price: '5.00' },
        ],
        [passportState]: { passport: null },
    }
    api.get.mockImplementation(async (path) => ({ data: await responses[path] }))
    api.post.mockResolvedValue({ data: { id: 99 } })
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
})

afterEach(async () => {
    await act(async () => root.unmount())
    router.dispose()
    client.clear()
    container.remove()
    notifyManager.setScheduler(defaultScheduler)
    vi.restoreAllMocks()
})

it('hydrates a draft, prices both lines from current directories and creates only on save', async () => {
    const today = dayjs().format('YYYY-MM-DD')
    await renderForm()
    expect(api.get).toHaveBeenCalledWith(detail)
    expect(container.textContent).toContain('Создание заявки на основе заявки №42')
    expect(inputs('Заказчик')[0].value).toBe(customer.name)
    expect(inputs('Объект')[0].value).toBe(site.name)
    expect(container.textContent).toContain(supplier.name)
    expect(container.textContent).toContain('Мария')
    expect(container.textContent).toContain('Дмитрий')
    expect(inputs('Количество').map((field) => field.value)).toEqual(['2.30', '4'])
    expect(inputs('Тип упаковки')[0].value).toBe(pack.name)
    expect(container.textContent).toContain('2.40 т')
    expect(container.querySelector('input[type="file"]')).toBeNull()
    for (const path of [sales, purchases]) {
        expect(api.get).toHaveBeenCalledWith(path, expect.objectContaining({ params: { products: [7, 8] } }))
    }
    expect(api.get).toHaveBeenCalledWith(passportState, {
        params: { product_id: 7, quantity: '2.30', target_status: 'draft' },
    })
    await click(container.querySelector('[aria-label="Открыть фильтры"]'))
    expect(inputs('Склад')[0].value).toBe(warehouse.name)
    for (const total of ['310,00 руб.', '135,00 руб.', '175,00 руб.']) expect(container.textContent).toContain(total)
    expectNoWrites()
    expect(save().disabled).toBe(false)

    const pending = Promise.withResolvers()
    api.post.mockReturnValue(pending.promise)
    await act(async () => {
        save().click()
        save().click()
    })
    expect(save().disabled).toBe(true)
    await submit()
    expect(api.post).toHaveBeenCalledExactlyOnceWith('/api/orders/', {
        id: '',
        client: 1,
        customer: 2,
        customer_object: 3,
        contacts: [4, 5],
        warehouse: 6,
        status: 'draft',
        order_date: today,
        delivery_date: today,
        delivery_from: '09:30',
        delivery_to: '12:00',
        samples: false,
        description: '',
        products: [
            { product: 7, quantity: '2.30', package: 9, price_at_sale: 100, price_at_purchase: 50 },
            { product: 8, quantity: 4, package: null, price_at_sale: 20, price_at_purchase: 5 },
        ],
        delivery: {
            carrier: null,
            driver: null,
            truck: null,
            delivery_cost: '',
            delivery_compensation: '',
            demurrage: '',
        },
    })
    await act(async () => pending.resolve({ data: { id: 99 } }))
    expect(router.state.location.pathname).toBe('/')
    expect(api.patch).not.toHaveBeenCalled()
    expect(responses[detail]).toEqual(original)
})

it('preserves edits on refetch and allows cancellation back to the filtered list without writing', async () => {
    await renderForm()
    await setValue(inputs('Количество')[1], '11')
    responses[detail].order_products = []
    await act(async () => client.invalidateQueries({ queryKey: orderKeys.all }))
    expect(inputs('Количество')[1].value).toBe('11')
    await click(button('Отмена'))
    await click(button('Уйти'))
    expect(router.state.location.search).toBe('?status=completed')
    expectNoWrites()
})

it('does not count automatic price resolution as a user edit', async () => {
    await renderForm()
    await click(button('Отмена'))
    expect(router.state.location.pathname).toBe('/')
    expectNoWrites()
})

it('clears the previous template when navigating between copy links and plain creation', async () => {
    await renderForm()
    responses['/api/orders/43/'] = { ...original, id: 43, order_products: [original.order_products[1]] }
    await act(async () => router.navigate('/orders/create?copyFrom=43'))
    expect(container.textContent).toContain('Создание заявки на основе заявки №43')
    expect(inputs('Количество').map((field) => field.value)).toEqual(['4'])
    await act(async () => router.navigate('/orders/create'))
    expect(inputs('Заказчик')[0].value).toBe('')
    expect(inputs('Количество')).toHaveLength(0)
    expect(inputs('Дата доставки')[0].value).toBe(dayjs().add(1, 'day').format('YYYY-MM-DD'))
    expectNoWrites()
})

it('keeps missing directory prices blank and blocks submission until manually supplied', async () => {
    responses[sales] = [responses[sales][1]]
    await renderForm()
    expect(save().disabled).toBe(true)
    await submit()
    expectNoWrites()
    await click(container.querySelector('[aria-label="Открыть фильтры"]'))
    const missing = container.querySelector('input[aria-invalid="true"]')
    expect(missing.value).toBe('')
    expect(container.textContent).toContain('Укажите цену')
    await setValue(missing, '121,50')
    responses[sales] = [{ product: powder, sale_price: '111' }, ...responses[sales]]
    await act(async () => client.refetchQueries({ type: 'active' }))
    expect(save().disabled).toBe(false)
    await click(button('Отмена'))
    await click(button('Остаться'))
    await click(save())
    expect(api.post.mock.calls[0][1].products[0].price_at_sale).toBe(121.5)
    expect(router.state.location.pathname).toBe('/')
})

it('allows replacing an unavailable supplier and product without silently dropping the quantity', async () => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
        x: 0,
        y: 0,
        top: 0,
        left: 0,
        right: 200,
        bottom: 36,
        width: 200,
        height: 36,
    })
    const option = (text) => [...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === text)
    responses[detail].client = { id: 101, name: 'Архив' }
    responses[detail].order_products[0].product = { id: 102 }
    client.setQueryData(orderKeys.resources(), {
        ...resources,
        clients: [supplier, responses[detail].client],
        products: [...resources.products, { id: 102, name: 'Снят с производства' }],
    })
    await renderForm()
    expect(container.querySelector('[role="alert"]').textContent).toMatch(/поставщик.*101.*товар.*102/i)
    const product = inputs('Продукция')[0]
    expect(product.value).toBe('')
    expect(save().disabled).toBe(true)
    await submit()
    expectNoWrites()

    await act(async () => {
        container
            .querySelector('[aria-labelledby~="client-label"]')
            .dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    })
    await click(option(supplier.name))
    expect(save().disabled).toBe(true)
    await act(async () => {
        product.focus()
        product.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    })
    await click(option(powder.name))
    expect(save().disabled).toBe(false)
    await click(save())
    expect(api.post.mock.calls[0][1].client).toBe(1)
    expect(api.post.mock.calls[0][1].products[0]).toMatchObject({ product: 7, quantity: '2.30', price_at_sale: 100 })
})

it.each([403, 404])('does not expose cached details while checking access or after HTTP %s', async (status) => {
    client.setQueryData(orderKeys.detail(42), original)
    const pending = Promise.withResolvers()
    responses[detail] = pending.promise
    await renderForm()
    expect(container.querySelector('[aria-label="Загрузка..."]')).not.toBeNull()
    expect(inputs('Количество')).toHaveLength(0)
    expect(save().disabled).toBe(true)
    await submit()
    await act(async () => pending.reject({ response: { status, data: { detail: 'Заявка недоступна' } } }))
    expect(container.textContent).toContain('Заявка недоступна')
    expect(inputs('Заказчик')).toHaveLength(0)
    expect(save().disabled).toBe(true)
    await submit()
    expectNoWrites()

    responses[detail] = original
    await click(container.querySelector('[aria-label="Перезагрузить"] button'))
    expect(inputs('Количество')).toHaveLength(2)
    expectNoWrites()
})

it('does not fetch an order in plain create mode', async () => {
    await renderForm('/orders/create')
    expect(api.get).toHaveBeenCalledExactlyOnceWith(directories)
    expect(inputs('Заказчик')[0].value).toBe('')
    expect(inputs('Количество')).toHaveLength(0)
    expectNoWrites()
})

it('keeps an invalid copy link out of both the detail API and normal create mode', async () => {
    await renderForm('/orders/create?copyFrom=oops')
    expect(api.get).toHaveBeenCalledExactlyOnceWith(directories)
    expect(container.querySelector('[role="alert"]').textContent).toContain('исходную заявку')
    expect(inputs('Заказчик')).toHaveLength(0)
    expect(save().disabled).toBe(true)
    await submit()
    expectNoWrites()
})

it('ignores a copy parameter when editing and keeps saved prices and line edits on PATCH', async () => {
    await renderForm('/orders/42/edit?copyFrom=98')
    expect(api.get).not.toHaveBeenCalledWith('/api/orders/98/')
    expect(save().disabled).toBe(true)
    await setValue(inputs('Количество')[1], '11')
    api.patch.mockResolvedValue({ data: { id: 42 } })
    await click(save())
    expect(api.post).not.toHaveBeenCalled()
    expect(api.patch).toHaveBeenCalledExactlyOnceWith(
        detail,
        expect.objectContaining({
            products: [
                { product: 7, quantity: '2.30', package: 9, price_at_sale: 999, price_at_purchase: 990 },
                { product: 8, quantity: '11', package: null, price_at_sale: 77, price_at_purchase: 33 },
            ],
        }),
    )
})

const otherSite = { id: 17, name: 'Вторая площадка' }
const otherSales = '/api/orders/construction_objects/17/prices/'
const prepareSites = () => {
    responses[directories] = {
        ...resources,
        customers: [{ ...customer, customer_objects: [site, otherSite] }, { id: 25, name: 'Заказчик Б', customer_objects: [] }],
    }
    responses[otherSales] = [
        { product: powder, sale_price: '0.00' },
        { product: bags, sale_price: '15.50' },
    ]
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
        x: 0, y: 0, top: 0, left: 0, right: 200, bottom: 36, width: 200, height: 36,
    })
}

const selectField = async (label, text) => {
    const input = inputs(label)[0]
    await act(async () => {
        input.focus()
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    })
    await click([...document.querySelectorAll('[role="option"]')].find((item) => item.textContent === text))
}

it('keeps the original object until confirmed and replaces only sale prices on PATCH', async () => {
    prepareSites()
    responses[detail].status = 'draft'
    await renderForm('/orders/42/edit')
    await selectField('Объект / Адрес', otherSite.name)
    expect(api.get.mock.calls.some(([url]) => url === otherSales)).toBe(false)
    const cancel = [...document.querySelectorAll('[role="dialog"] button')].find((item) => item.textContent === 'Отмена')
    await click(cancel)
    expect(inputs('Объект / Адрес')[0].value).toBe(site.name)
    expect(save().disabled).toBe(true)
    await selectField('Объект / Адрес', otherSite.name)
    await click(button('Заменить цены'))
    expect(api.get).toHaveBeenCalledWith(otherSales, expect.objectContaining({ params: { products: [7, 8] } }))
    api.patch.mockResolvedValue({ data: { id: 42 } })
    await click(save())
    expect(api.patch.mock.calls[0][1]).toMatchObject({
        customer_object: 17,
        products: [
            { price_at_sale: 0, price_at_purchase: 990 },
            { price_at_sale: 15.5, price_at_purchase: 33 },
        ],
    })
})

it('copies to another object of the same customer using its current prices', async () => {
    prepareSites()
    await renderForm()
    await selectField('Объект / Адрес', otherSite.name)
    await click(save())
    expect(api.post.mock.calls[0][1]).toMatchObject({
        customer_object: 17,
        products: [{ price_at_sale: 0, price_at_purchase: 50 }, { price_at_sale: 15.5, price_at_purchase: 5 }],
    })
})

it('clears sales on customer change and skips pricing without an object', async () => {
    prepareSites()
    await renderForm()
    api.get.mockClear()
    await selectField('Заказчик', 'Заказчик Б')
    expect(inputs('Объект / Адрес')[0].value).toBe('')
    expect(api.get.mock.calls.some(([url]) => url.endsWith('/prices/'))).toBe(false)
    expect(save().disabled).toBe(true)
})

it.each([[403, 'Нет доступа к ценам объекта'], [500, 'Ошибка загрузки цен объекта']])(
    'reports sales lookup failure %i separately from a missing quote',
    async (status, message) => {
        const get = api.get.getMockImplementation()
        api.get.mockImplementation((path, config) =>
            path === sales ? Promise.reject({ response: { status } }) : get(path, config),
        )
        await renderForm()
        expect(container.textContent).toContain(message)
        expect(container.textContent).not.toContain('не найдена справочная цена')
        expect(save().disabled).toBe(true)
    },
)

it('aborts an obsolete copy lookup and ignores its late response', async () => {
    prepareSites()
    const pending = Promise.withResolvers()
    responses[sales] = pending.promise
    await renderForm()
    const [, config] = api.get.mock.calls.find(([url]) => url === sales)
    expect(config.paramsSerializer).toEqual({ indexes: null })
    await selectField('Объект / Адрес', otherSite.name)
    expect(config.signal.aborted).toBe(true)
    await act(async () => pending.resolve([{ product: powder, sale_price: '777' }]))
    await click(save())
    expect(api.post.mock.calls[0][1].products.map((row) => row.price_at_sale)).toEqual([0, 15.5])
})

it('preserves stored prices after a directory refresh and an unrelated edit', async () => {
    await renderForm('/orders/42/edit')
    responses[sales] = [{ product: powder, sale_price: '555' }]
    await act(async () => {
        await client.invalidateQueries({ queryKey: ['construction-object-prices', site.id] })
    })
    expect(save().disabled).toBe(true)
    const note = container.querySelector('textarea:not([aria-hidden="true"])')
    await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(note, 'Изменено')
        note.dispatchEvent(new Event('input', { bubbles: true }))
    })
    api.patch.mockResolvedValue({ data: { id: 42 } })
    await click(save())
    expect(api.patch.mock.calls[0][1]).toMatchObject({
        description: 'Изменено',
        products: [{ price_at_sale: 999, price_at_purchase: 990 }, { price_at_sale: 77, price_at_purchase: 33 }],
    })
})

it('skips the sales endpoint when the template has a customer but no object', async () => {
    responses[detail].customer_object = null
    await renderForm()
    expect(api.get.mock.calls.some(([url]) => url.includes('/construction_objects/') || url.includes('/customers/'))).toBe(false)
    expect(api.get).toHaveBeenCalledWith(purchases, expect.anything())
    expect(save().disabled).toBe(true)
})
