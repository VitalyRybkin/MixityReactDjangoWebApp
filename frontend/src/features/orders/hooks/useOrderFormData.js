import { useEffect, useRef, useState } from 'react'

import { emptyDeliveryInfo } from '../utils/order.form.constants.js'
import { mapOrderToCreateForm, mapOrderToForm } from '../utils/order.form.mappers.js'

// Directory prices arrive after initialization. Manual changes still affect
// the snapshot through the price revision fields set by handlePriceChange.
const ignoreDirectoryPrices = (key, value) =>
    key === 'price_at_sale' || key === 'price_at_purchase' ? undefined : value

const makeSnapshot = ({ form, products, delivery, isCopy }) =>
    JSON.stringify({ form, products, delivery }, isCopy ? ignoreDirectoryPrices : undefined)

export function useOrderFormData({
    isEdit,
    isCopy = false,
    order,
    orderResources,
    isLoadingPage,
    pageLoadError,
    form,
    orderProducts,
    orderDelivery,
    setForm,
    setOrderProducts,
    setOrderDelivery,
    normalizeOrderProducts,
}) {
    const [initialSnapshot, setInitialSnapshot] = useState(null)
    const [isInitialized, setIsInitialized] = useState(false)
    const [isDirty, setIsDirty] = useState(false)
    const [unavailable, setUnavailable] = useState([])

    // A ref is updated synchronously, so a background query refresh (or a
    // second effect run in StrictMode) cannot reinitialize the same order.
    const initializedForRef = useRef(null)

    useEffect(() => {
        if (!isInitialized || initialSnapshot === null) {
            return
        }

        const currentSnapshot = makeSnapshot({
            form,
            products: orderProducts,
            delivery: orderDelivery,
            isCopy,
        })

        setIsDirty(currentSnapshot !== initialSnapshot)
    }, [form, orderProducts, orderDelivery, initialSnapshot, isInitialized, isCopy])

    useEffect(() => {
        if ((!isEdit && !isCopy) || !order?.id || !orderResources || isLoadingPage || pageLoadError) {
            return
        }

        const initializationKey = `${isCopy ? 'copy' : 'order'}:${order.id}`
        if (initializedForRef.current === initializationKey) {
            return
        }

        const copy = isCopy ? mapOrderToCreateForm(order, orderResources) : null
        const mappedForm = copy ? copy.form : mapOrderToForm(order, orderResources)
        const mappedProducts = normalizeOrderProducts(copy ? copy.items : order.order_products)
        const mappedDelivery = copy ? emptyDeliveryInfo : order.order_delivery ?? order.delivery ?? orderDelivery

        // Mark the order as initialized before any state updates. A refetch of
        // resources/order data must not overwrite unsaved form or passport edits.
        initializedForRef.current = initializationKey

        setForm(mappedForm)
        setOrderProducts(mappedProducts)
        setOrderDelivery(mappedDelivery)
        setUnavailable(copy?.unavailable ?? [])

        setInitialSnapshot(
            makeSnapshot({
                form: mappedForm,
                products: mappedProducts,
                delivery: mappedDelivery,
                isCopy,
            }),
        )

        setIsDirty(false)
        setIsInitialized(true)
    }, [
        isEdit,
        isCopy,
        order,
        orderResources,
        isLoadingPage,
        pageLoadError,
        normalizeOrderProducts,
        orderDelivery,
        setForm,
        setOrderProducts,
        setOrderDelivery,
    ])

    useEffect(() => {
        if (isEdit || isCopy || isLoadingPage || pageLoadError || initializedForRef.current === 'create') {
            return
        }

        initializedForRef.current = 'create'

        setInitialSnapshot(
            makeSnapshot({
                form,
                products: orderProducts,
                delivery: orderDelivery,
            }),
        )

        setIsDirty(false)
        setIsInitialized(true)
    }, [isEdit, isCopy, isLoadingPage, pageLoadError, form, orderProducts, orderDelivery])

    const markClean = () => {
        setInitialSnapshot(
            makeSnapshot({
                form,
                products: orderProducts,
                delivery: orderDelivery,
                isCopy,
            }),
        )

        setIsDirty(false)
    }

    return {
        isInitialized,
        isDirty,
        unavailable,
        markClean,
    }
}
