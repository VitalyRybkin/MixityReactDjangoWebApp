// Keep API payload and UI monetary arithmetic independent of React.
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
        repair_company_id: filters.repairCompanyId ?? filters.repair_company_id,
        direction: serializeSelections(filters.directions ?? filters.direction),
        provider_type: serializeSelections(filters.providers ?? filters.providerType ?? filters.provider_type),
        service_type: serializeSelections(filters.types ?? filters.serviceType ?? filters.service_type),
        composition: serializeSelections(filters.compositions ?? filters.composition),
        item_category: filters.itemCategory ?? filters.item_category,
        item_name: filters.itemName ?? filters.item_name,
    }

    return Object.fromEntries(
        Object.entries(params)
            .map(([key, value]) => [key, typeof value === 'string' ? value.trim() : value])
            .filter(([, value]) => value != null && value !== ''),
    )
}

export const makeParams = (filters, page = 1) => ({
    page,
    page_size: 10,
    ...makeFilterParams(filters),
})

export const toForm = (request) => ({
    service_date: request.service_date || '',
    closing_date: request.closing_date || '',
    direction: request.direction || 'site_work',
    status: request.status === 'completed' ? 'closed' : (request.status === 'created' ? 'open' : (request.status || 'open')),
    customerId: String(relationId(request.customer) || ''),
    construction_object: String(relationId(request.construction_object) || ''),
    rental_contract: String(relationId(request.rental_contract) || ''),
    providerType: request.carrier != null ? 'carrier' : 'repair_company',
    providerId: String(relationId(request.carrier ?? request.repair_company) || ''),
    description: request.description || '',
    items: (request.items || []).map((row) => ({
        localId: `existing-${row.id}`,
        category: row.category,
        name: row.name,
        service: String(relationId(row.service) || ''),
        transport_service: String(relationId(row.transport_service) || ''),
        quantity: String(row.quantity),
        cost_per_unit: String(row.cost_per_unit),
        rebill_amount: row.is_rebillable ? String(row.rebill_amount) : '0.00',
        is_rebillable: Boolean(row.is_rebillable),
    })),
})

export const validateForm = (form) => {
    const errors = []
    if (!['open', 'closed'].includes(form.status)) errors.push('Выберите статус заявки.')
    if (form.status === 'closed' && !form.closing_date) errors.push('Укажите дату закрытия заявки.')
    if (form.status === 'open' && form.closing_date) errors.push('Дата закрытия допустима только при статусе «Закрыта».')
    if (!form.service_date) errors.push('Укажите дату услуги.')
    if (!form.direction) errors.push('Выберите направление.')
    if (!positiveId(form.construction_object)) errors.push('Выберите объект.')
    if (!positiveId(form.rental_contract)) errors.push('Выберите договор аренды.')
    if (!positiveId(form.providerId)) errors.push('Выберите исполнителя.')
    if (!form.items.length) errors.push('Добавьте хотя бы одну позицию.')
    if (form.providerType === 'carrier' && form.items.some((item) => item.category === 'specialist')) {
        errors.push('Перевозчик не может выполнять услуги специалиста.')
    }
    if (['delivery', 'return'].includes(form.direction) && !form.items.some((item) => item.category === 'transport')) {
        errors.push('Для доставки и возврата необходима транспортная позиция.')
    }
    form.items.forEach((item, index) => {
        if (!item.name.trim()) errors.push(`Позиция ${index + 1}: укажите наименование.`)
        // Existing free-text transport items remain valid for historical edits.
        if (item.category === 'transport' && !positiveId(item.transport_service)
            && !String(item.localId).startsWith('existing-')) {
            errors.push(`Позиция ${index + 1}: выберите транспортную услугу из справочника.`)
        }
        if (!/^\d{1,7}(?:[.,]\d{1,3})?$/.test(item.quantity) || Number(item.quantity.replace(',', '.')) <= 0) {
            errors.push(`Позиция ${index + 1}: количество должно быть положительным (до 3 знаков).`)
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

const itemPayload = ({ category, name, service, transport_service, quantity, cost_per_unit, rebill_amount, is_rebillable }) => ({
    category,
    name: name.trim(),
    ...(category === 'specialist' && positiveId(service) ? { service: positiveId(service) } : {}),
    ...(category === 'transport' && positiveId(transport_service)
        ? { transport_service: positiveId(transport_service) } : {}),
    quantity: quantity.replace(',', '.'),
    cost_per_unit: cost_per_unit.replace(',', '.'),
    rebill_amount: is_rebillable ? rebill_amount.replace(',', '.') : '0.00',
    is_rebillable,
})

export const toPayload = (form, original = null) => {
    const providerId = positiveId(form.providerId)
    const payload = {
        service_date: form.service_date,
        ...(Object.prototype.hasOwnProperty.call(form, 'closing_date')
            ? { closing_date: form.closing_date || null }
            : {}),
        direction: form.direction,
        status: form.status,
        construction_object: positiveId(form.construction_object),
        rental_contract: positiveId(form.rental_contract),
        carrier: form.providerType === 'carrier' ? providerId : null,
        repair_company: form.providerType === 'repair_company' ? providerId : null,
        description: form.description,
        items: form.items.map(itemPayload),
    }
    // An unchanged specification must not be deleted and reinserted by a status-only PATCH.
    if (original) {
        if (Object.prototype.hasOwnProperty.call(payload, 'closing_date')
            && payload.closing_date === (original.closing_date || null)) {
            delete payload.closing_date
        }
        const existingItems = toForm(original).items.map(itemPayload)
        if (JSON.stringify(payload.items) === JSON.stringify(existingItems)) delete payload.items

        // Archived links must survive an unchanged PATCH. The existing object/contract is
        // not offered in active selectors, but it remains linked unless the user changes it.
        if (positiveId(form.construction_object) === relationId(original.construction_object)) {
            delete payload.construction_object
        }
        if (positiveId(form.rental_contract) === relationId(original.rental_contract)) {
            delete payload.rental_contract
        }
        const originalType = original.carrier != null ? 'carrier' : 'repair_company'
        const originalProviderId = relationId(original.carrier ?? original.repair_company)
        if (form.providerType === originalType && providerId === originalProviderId) {
            delete payload.carrier
            delete payload.repair_company
        }
    }
    return payload
}

const parseFixed = (value, places) => {
    const raw = String(value ?? '').replace(',', '.')
    if (!/^\d+(?:\.\d+)?$/.test(raw)) return 0n
    const [whole, part = ''] = raw.split('.')
    if (part.length > places) return 0n
    return BigInt(whole) * (10n ** BigInt(places)) + BigInt(part.padEnd(places, '0') || '0')
}

// Match the backend's half-up rounding of each line's internal expenses.
export const costInCents = (row) => {
    const qtyMilli = parseFixed(row.quantity, 3)
    const unitCostCents = parseFixed(row.cost_per_unit, 2)
    return (qtyMilli * unitCostCents + 500n) / 1000n
}

export const rebillChanges = (row, isRebillable) => {
    const cents = isRebillable ? costInCents(row) : 0n
    return {
        is_rebillable: isRebillable,
        rebill_amount: `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`,
    }
}

export const previewTotals = (items) => {
    const zero = () => ({ cost: 0n, charge: 0n, margin: 0n })
    const categories = { transport: zero(), specialist: zero() }
    for (const row of items) {
        if (!categories[row.category]) continue
        categories[row.category].cost += costInCents(row)
        if (row.is_rebillable) categories[row.category].charge += parseFixed(row.rebill_amount, 2)
    }
    const overall = zero()
    for (const entry of Object.values(categories)) {
        entry.margin = entry.charge - entry.cost
        overall.cost += entry.cost
        overall.charge += entry.charge
    }
    overall.margin = overall.charge - overall.cost
    return { ...overall, by_category: categories }
}

export const formatCents = (value) => {
    const cents = typeof value === 'bigint' ? value : BigInt(value)
    const sign = cents < 0n ? '−' : ''
    const absolute = cents < 0n ? -cents : cents
    const int = absolute / 100n
    const fraction = String(absolute % 100n).padStart(2, '0')
    const separated = String(int).replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
    return `${sign}${separated},${fraction} ₽`
}
