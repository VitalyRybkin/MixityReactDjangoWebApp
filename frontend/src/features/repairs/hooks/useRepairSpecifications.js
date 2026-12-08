import { useMemo, useState } from 'react'

import { formatFixed, normalizeDecimal, parseFixed } from '../../../utils/decimal.js'

const createSpecificationRow = (type) => ({
    id: crypto.randomUUID(),
    type,
    serviceId: '',
    partId: '',
    quantity: '',
    price_per_item: '',
    is_rebillable: false,
})

const normalizeQuantity = (item) => normalizeDecimal(item.quantity, 8, item.type === 'service' ? 1 : 2)
const normalizePrice = (value) => normalizeDecimal(value, 8, 2)

const calculateTotal = (items, rebillableOnly = false) => {
    const total = items.reduce((sum, item) => {
        if (rebillableOnly && !item.is_rebillable) return sum
        const quantity = parseFixed(item.quantity, 2) ?? 0n
        const pricePerItem = parseFixed(item.price_per_item, 2) ?? 0n
        return sum + quantity * pricePerItem
    }, 0n)

    // The backend sums the unrounded products and serializes the aggregate to cents.
    const cents = total / 100n
    const remainder = total % 100n
    const roundUp = remainder > 50n || (remainder === 50n && cents % 2n === 1n)
    return formatFixed(cents + (roundUp ? 1n : 0n), 2)
}

export function useRepairSpecifications() {
    const [repairRequestSpecifications, setRepairRequestSpecifications] = useState([])
    const [specificationErrors, setSpecificationErrors] = useState({})

    const serviceSpecifications = useMemo(
        () => repairRequestSpecifications.filter((item) => item.type === 'service'),
        [repairRequestSpecifications],
    )

    const partSpecifications = useMemo(
        () => repairRequestSpecifications.filter((item) => item.type === 'part'),
        [repairRequestSpecifications],
    )

    const totalPrice = useMemo(
        () => calculateTotal(repairRequestSpecifications),
        [repairRequestSpecifications],
    )

    const totalRebillablePrice = useMemo(
        () => calculateTotal(repairRequestSpecifications, true),
        [repairRequestSpecifications],
    )

    const totalServicesPrice = useMemo(
        () => calculateTotal(serviceSpecifications),
        [serviceSpecifications],
    )

    const totalServicesPriceRebillable = useMemo(
        () => calculateTotal(serviceSpecifications, true),
        [serviceSpecifications],
    )

    const totalPartsPrice = useMemo(
        () => calculateTotal(partSpecifications),
        [partSpecifications],
    )

    const totalPartsPriceRebillable = useMemo(
        () => calculateTotal(partSpecifications, true),
        [partSpecifications],
    )

    const normalizeSpecifications = (items = []) =>
        items.map((item) => ({
            id: item.id ?? crypto.randomUUID(),
            type: item.service ? 'service' : 'part',
            serviceId: item.service?.id ?? '',
            partId: item.part?.id ?? '',
            service: item.service,
            part: item.part,
            quantity: item.quantity ?? '',
            price_per_item: item.price_per_item ?? '',
            is_rebillable: Boolean(item.is_rebillable),
        }))

    const buildSpecificationsPayload = (items = repairRequestSpecifications) =>
        items.map((item) => ({
            service: item.type === 'service' ? item.serviceId || null : null,
            part: item.type === 'part' ? item.partId || null : null,
            quantity: normalizeQuantity(item),
            price_per_item: normalizePrice(item.price_per_item),
            is_rebillable: Boolean(item.is_rebillable),
        }))

    const validate = () => {
        const errors = {}

        repairRequestSpecifications.forEach((item) => {
            const rowErrors = {}

            if (item.type === 'service' && !item.serviceId) {
                rowErrors.serviceId = 'Выберите услугу.'
            }

            if (item.type === 'part' && !item.partId) {
                rowErrors.partId = 'Выберите запчасть.'
            }

            const quantity = normalizeQuantity(item)
            if (item.type === 'service' && quantity === null) {
                rowErrors.quantity = 'Укажите количество от 0 с шагом 0,1.'
            }
            if (item.type === 'part' && (quantity === null || parseFixed(quantity, 2) < 100n)) {
                rowErrors.quantity = 'Количество должно быть не меньше 1 и содержать не более двух знаков после запятой.'
            }

            if (normalizePrice(item.price_per_item) === null) {
                rowErrors.price_per_item = 'Укажите корректную цену.'
            }

            if (Object.keys(rowErrors).length > 0) {
                errors[item.id] = rowErrors
            }
        })

        setSpecificationErrors(errors)

        return Object.keys(errors).length === 0
    }

    const handleAddService = () => {
        setRepairRequestSpecifications((prev) => [
            ...prev,
            createSpecificationRow('service'),
        ])
    }

    const handleAddPart = () => {
        setRepairRequestSpecifications((prev) => [
            ...prev,
            createSpecificationRow('part'),
        ])
    }

    const handleChange = (rowId, updates) => {
        setRepairRequestSpecifications((prev) =>
            prev.map((item) =>
                item.id === rowId
                    ? {
                        ...item,
                        ...updates,
                    }
                    : item,
            ),
        )

        setSpecificationErrors((prev) => {
            if (!prev[rowId]) {
                return prev
            }

            const next = { ...prev }
            delete next[rowId]

            return next
        })
    }

    const handleRemove = (rowId) => {
        setRepairRequestSpecifications((prev) =>
            prev.filter((item) => item.id !== rowId),
        )

        setSpecificationErrors((prev) => {
            if (!prev[rowId]) {
                return prev
            }

            const next = { ...prev }
            delete next[rowId]

            return next
        })
    }

    return {
        specifications: repairRequestSpecifications,
        setSpecifications: setRepairRequestSpecifications,

        serviceSpecifications,
        partSpecifications,

        specificationErrors,

        totalPrice,
        totalRebillablePrice,

        totalServicesPrice,
        totalServicesPriceRebillable,

        totalPartsPrice,
        totalPartsPriceRebillable,

        normalizeSpecifications,
        buildSpecificationsPayload,
        validate,

        handleAddService,
        handleAddPart,
        handleChange,
        handleRemove,
    }
}
