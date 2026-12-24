import { formatFixed, normalizeDecimal, parseFixed } from '../../../utils/decimal.js'

export const positiveId = (value) => {
    const id = Number(value)
    return Number.isSafeInteger(id) && id > 0 ? id : null
}

export const relationId = (value) => {
    if (value && typeof value === 'object') return positiveId(value.id)
    return positiveId(value)
}

const serializeSelections = (value) => {
    const selections = Array.isArray(value) ? value : [value]
    const parts = selections
        .flatMap((selection) => String(selection ?? '').split(','))
        .map((selection) => selection.trim())
        .filter(Boolean)

    return [...new Set(parts)].sort().join(',')
}

export const makeFilterParams = (filters = {}) => {
    const params = {
        date_from: filters.dateFrom ?? filters.date_from,
        date_to: filters.dateTo ?? filters.date_to,
        status: filters.status,
        customer_id: filters.customerId ?? filters.customer_id,
        object_id: filters.objectId ?? filters.constructionObjectId ?? filters.object_id,
        rental_contract_id: filters.rentalContractId ?? filters.rental_contract_id,
        carrier_id: filters.carrierId ?? filters.carrier_id,
        direction: serializeSelections(filters.directions ?? filters.direction),
        item_name: filters.itemName ?? filters.item_name,
    }

    return Object.fromEntries(
        Object.entries(params)
            .map(([key, value]) => [key, typeof value === 'string' ? value.trim() : value])
            .filter(([, value]) => value != null && value !== ''),
    )
}

export const makeParams = (filters, page = 1, pageSize = 10) => ({
    page,
    page_size: pageSize,
    ...makeFilterParams(filters),
})

const itemToForm = (row) => ({
    localId: `existing-${row.id}`,
    name: row.name,
    transport_service: String(relationId(row.transport_service) || ''),
    quantity: String(row.quantity),
    cost_per_unit: String(row.cost_per_unit),
    rebill_amount: row.is_rebillable ? String(row.rebill_amount) : '0.00',
    is_rebillable: Boolean(row.is_rebillable),
})

export const toForm = (request) => ({
    service_date: request.service_date || '',
    closing_date: request.closing_date || '',
    direction: request.direction || 'site_work',
    status: request.status === 'completed' ? 'closed' : (request.status === 'created' ? 'open' : (request.status || 'open')),
    customerId: String(relationId(request.customer) || ''),
    construction_object: String(relationId(request.construction_object) || ''),
    rental_contract: String(relationId(request.rental_contract) || ''),
    carrier: String(relationId(request.carrier) || ''),
    description: request.description || '',
    items: (request.items || []).map(itemToForm),
})

const transportQuantity = (value) => normalizeDecimal(value, 7, 1)
const decimalText = (value) => String(value ?? '').replace(',', '.')
const toMoneyText = (value) => {
    const cents = parseFixed(value, 2)
    return cents === null ? decimalText(value) : formatFixed(cents, 2)
}

const itemPayload = ({ name, transport_service, quantity, cost_per_unit, rebill_amount, is_rebillable }) => ({
    name: name.trim(),
    transport_service: positiveId(transport_service),
    quantity: transportQuantity(quantity) ?? decimalText(quantity),
    cost_per_unit: toMoneyText(cost_per_unit),
    rebill_amount: is_rebillable ? toMoneyText(rebill_amount) : '0.00',
    is_rebillable,
})

const hasSameItems = (items, original) =>
    JSON.stringify(items.map(itemPayload)) === JSON.stringify((original.items || []).map(itemToForm).map(itemPayload))

export const validateForm = (form, original = null) => {
    const errors = []
    const legacyClosingDate = original?.status === 'closed' && !original.closing_date
    if (!['open', 'closed'].includes(form.status)) errors.push('Выберите статус заявки.')
    if (form.status === 'closed' && !form.closing_date && !legacyClosingDate) {
        errors.push('Укажите дату закрытия заявки.')
    }
    if (form.status === 'open' && form.closing_date) errors.push('Дата закрытия допустима только при статусе «Закрыта».')
    if (!form.service_date) errors.push('Укажите дату услуги.')
    if (!form.direction) errors.push('Выберите направление.')
    if (!positiveId(form.construction_object)) errors.push('Выберите объект.')
    if (!positiveId(form.rental_contract)) errors.push('Выберите договор аренды.')
    if (!positiveId(form.carrier)) errors.push('Выберите перевозчика.')
    if (!form.items.length) errors.push('Добавьте хотя бы одну позицию.')
    if (original && hasSameItems(form.items, original)) return errors

    form.items.forEach((item, index) => {
        if (!item.name.trim()) errors.push(`Позиция ${index + 1}: укажите наименование.`)
        // Historical transport rows can retain a name without a catalog link.
        if (!positiveId(item.transport_service) && !String(item.localId).startsWith('existing-')) {
            errors.push(`Позиция ${index + 1}: выберите транспортную услугу из справочника.`)
        }
        if (transportQuantity(item.quantity) === null) {
            errors.push(`Позиция ${index + 1}: укажите неотрицательное количество с шагом 0,1 (до 7 цифр до запятой).`)
        }
        if (!/^\d{1,10}(?:[.,]\d{1,2})?$/.test(item.cost_per_unit)) {
            errors.push(`Позиция ${index + 1}: цена должна быть неотрицательной (до 2 знаков).`)
        }
        if (item.is_rebillable && !/^\d{1,17}(?:[.,]\d{1,2})?$/.test(item.rebill_amount)) {
            errors.push(`Позиция ${index + 1}: сумма к перевыставлению должна быть неотрицательной (до 2 знаков).`)
        }
    })
    return errors
}

// The full payload is used for POST/PUT. Pass the saved request for a PATCH.
export const toPayload = (form, original = null) => {
    const payload = {
        service_date: form.service_date,
        closing_date: form.closing_date || null,
        direction: form.direction,
        status: form.status,
        construction_object: positiveId(form.construction_object),
        rental_contract: positiveId(form.rental_contract),
        carrier: positiveId(form.carrier),
        description: form.description,
        items: form.items.map(itemPayload),
    }

    if (original) {
        if (payload.closing_date === (original.closing_date || null)) delete payload.closing_date
        // A supplied specification replaces all saved rows. Omit an unchanged one.
        if (hasSameItems(form.items, original)) delete payload.items
        for (const field of ['construction_object', 'rental_contract', 'carrier']) {
            if (payload[field] === relationId(original[field])) delete payload[field]
        }
    }
    return payload
}

// Match backend rounding of each line to the nearest cent, with halves rounded up.
export const costInCents = (row) => {
    const quantity = parseFixed(row.quantity, 3) ?? 0n
    const unitCost = parseFixed(row.cost_per_unit, 2) ?? 0n
    return (quantity * unitCost + 500n) / 1000n
}

export const rebillChanges = (row, isRebillable) => ({
    is_rebillable: isRebillable,
    rebill_amount: formatFixed(isRebillable ? costInCents(row) : 0n, 2),
})

export const previewTotals = (items) => {
    let cost = 0n
    let charge = 0n
    for (const row of items) {
        cost += costInCents(row)
        if (row.is_rebillable) charge += parseFixed(row.rebill_amount, 2) ?? 0n
    }
    return { cost, charge, margin: charge - cost }
}

export const formTotals = (items, original) => {
    if (original?.totals && hasSameItems(items, original)) {
        const cost = parseFixed(original.totals.cost, 2)
        const charge = parseFixed(original.totals.charge, 2)
        if (cost !== null && charge !== null) return { cost, charge, margin: charge - cost }
    }
    return previewTotals(items)
}

export const formatCents = (cents) => {
    const sign = cents < 0n ? '−' : ''
    const [int, fraction] = formatFixed(cents < 0n ? -cents : cents, 2).split('.')
    const separated = int.replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
    return `${sign}${separated},${fraction} ₽`
}
