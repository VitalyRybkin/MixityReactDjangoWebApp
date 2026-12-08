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
    rebill_amount: '0.00',
})

const normalizeQuantity = (item) => normalizeDecimal(item.quantity, 8, item.type === 'service' ? 1 : 2)
const normalizePrice = (value) => normalizeDecimal(value, 8, 2)
const isValidRebillAmount = (value) => /^\d{1,17}(?:[.,]\d{1,2})?$/.test(value)
const hasUnchangedRelation = (item) =>
    item.type === 'service' ? item.serviceId === item.service?.id : item.partId === item.part?.id
const hasUnchangedQuantity = (item) => item.quantity === item.savedQuantity && hasUnchangedRelation(item)
const hasUnchangedPrice = (item) => item.price_per_item === item.savedPrice && hasUnchangedRelation(item)

const rebillingPayload = (item) => {
    const amount = item.is_rebillable ? formatFixed(parseFixed(item.rebill_amount, 2), 2) : '0.00'
    if (item.is_rebillable === item.savedRebillable && amount === item.savedRebillAmount) return {}
    return { is_rebillable: item.is_rebillable, rebill_amount: amount }
}

const lineExpense = (item) =>
    (parseFixed(item.quantity, 2) ?? 0n) * (parseFixed(item.price_per_item, 2) ?? 0n)

const formatExpense = (total) => {
    // Match backend rounding to cents, including ties rounded to even.
    const cents = total / 100n
    const remainder = total % 100n
    const roundUp = remainder > 50n || (remainder === 50n && cents % 2n === 1n)
    return formatFixed(cents + (roundUp ? 1n : 0n), 2)
}

const calculateTotal = (items) =>
    formatExpense(items.reduce((sum, item) => sum + lineExpense(item), 0n))

const calculateReimbursement = (items) =>
    formatFixed(items.reduce((sum, item) => (
        item.is_rebillable ? sum + (parseFixed(item.rebill_amount, 2) ?? 0n) : sum
    ), 0n), 2)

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
        () => calculateReimbursement(repairRequestSpecifications),
        [repairRequestSpecifications],
    )

    const totalServicesPrice = useMemo(
        () => calculateTotal(serviceSpecifications),
        [serviceSpecifications],
    )

    const totalServicesPriceRebillable = useMemo(
        () => calculateReimbursement(serviceSpecifications),
        [serviceSpecifications],
    )

    const totalPartsPrice = useMemo(
        () => calculateTotal(partSpecifications),
        [partSpecifications],
    )

    const totalPartsPriceRebillable = useMemo(
        () => calculateReimbursement(partSpecifications),
        [partSpecifications],
    )

    const normalizeSpecifications = (items = []) => items.map((item) => {
        const isRebillable = Boolean(item.is_rebillable)
        const rebillAmount = isRebillable ? item.rebill_amount ?? '0.00' : '0.00'
        return {
            id: item.id ?? crypto.randomUUID(),
            type: item.service ? 'service' : 'part',
            serviceId: item.service?.id ?? '',
            partId: item.part?.id ?? '',
            service: item.service,
            part: item.part,
            quantity: item.quantity ?? '',
            savedQuantity: item.quantity ?? '',
            price_per_item: item.price_per_item ?? '',
            savedPrice: item.price_per_item ?? '',
            is_rebillable: isRebillable,
            savedRebillable: isRebillable,
            rebill_amount: rebillAmount,
            savedRebillAmount: rebillAmount,
        }
    })

    const buildSpecificationsPayload = (items = repairRequestSpecifications, isEdit = false) =>
        items.map((item) => ({
            ...(isEdit && { id: Number.isInteger(item.id) ? item.id : null }),
            ...(!hasUnchangedRelation(item) && {
                service: item.type === 'service' ? item.serviceId || null : null,
                part: item.type === 'part' ? item.partId || null : null,
            }),
            ...(!hasUnchangedQuantity(item) && { quantity: normalizeQuantity(item) }),
            ...(!hasUnchangedPrice(item) && { price_per_item: normalizePrice(item.price_per_item) }),
            ...rebillingPayload(item),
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

            if (!hasUnchangedQuantity(item)) {
                const quantity = normalizeQuantity(item)
                if (item.type === 'service' && quantity === null) {
                    rowErrors.quantity = 'Укажите количество от 0 с шагом 0,1.'
                }
                if (item.type === 'part' && (quantity === null || parseFixed(quantity, 2) < 100n)) {
                    rowErrors.quantity = 'Количество должно быть не меньше 1 и содержать не более двух знаков после запятой.'
                }
            }

            if (!hasUnchangedPrice(item) && normalizePrice(item.price_per_item) === null) {
                rowErrors.price_per_item = 'Укажите корректную цену.'
            }

            if (item.is_rebillable && !isValidRebillAmount(item.rebill_amount)) {
                rowErrors.rebill_amount = 'Укажите неотрицательную сумму с точностью до двух знаков после запятой.'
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
            prev.map((item) => {
                if (item.id !== rowId) return item
                const next = { ...item, ...updates }
                if (!next.is_rebillable) next.rebill_amount = '0.00'
                else if (!item.is_rebillable) next.rebill_amount = formatExpense(lineExpense(next))
                return next
            }),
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
