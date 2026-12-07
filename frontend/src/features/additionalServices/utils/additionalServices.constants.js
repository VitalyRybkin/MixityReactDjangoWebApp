export const DIRECTIONS = {
    delivery: 'Доставка оборудования',
    return: 'Возврат оборудования',
    site_work: 'Работы на объекте',
}

export const STATUSES = {
    open: 'Открыта',
    closed: 'Закрыта',
}

export const DIRECTION_OPTIONS = Object.entries(DIRECTIONS).map(([id, name]) => ({ id, name }))
export const STATUS_OPTIONS = Object.entries(STATUSES).map(([id, name]) => ({ id, name }))

export const INITIAL_FILTERS = {
    dateFrom: '',
    dateTo: '',
    directions: [],
    status: '',
    customerId: '',
    objectId: '',
    rentalContractId: '',
    carrierId: '',
    itemName: '',
}

export const localISODate = () => {
    const now = new Date()
    return [
        now.getFullYear(),
        String(now.getMonth() + 1).padStart(2, '0'),
        String(now.getDate()).padStart(2, '0'),
    ].join('-')
}

export const emptyItem = () => ({
    localId: `${Date.now()}_${Math.random().toString(36).slice(2)}`,
    name: '',
    transport_service: '',
    quantity: '',
    cost_per_unit: '',
    rebill_amount: '0.00',
    is_rebillable: false,
})

export const emptyForm = () => ({
    service_date: localISODate(),
    closing_date: '',
    direction: 'site_work',
    status: 'open',
    customerId: '',
    construction_object: '',
    rental_contract: '',
    carrier: '',
    description: '',
    items: [],
})
