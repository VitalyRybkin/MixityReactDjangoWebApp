import { useContext, useMemo, useState } from 'react'

import { Autocomplete, Box, Divider, Stack, TextField, Typography } from '@mui/material'

import AppSidebar from '../../../layouts/AppSidebar.jsx'
import { useEditablePrices } from '../hooks/useEditablePrices.js'
import { useOrderTotals } from '../hooks/useOrderTotals.js'
import { DeliveryContext } from '../utils/DeliveryContext.js'
import { handlePriceChange } from '../utils/handlePriceChange.js'
import { getSalesObjectId } from '../utils/orderPrices.js'
import { getProductId } from '../utils/orderProducts.js'

import OrderDeliveryDetail from './OrderDeliveryDetail.jsx'
import { orderDetailSideBarSx as sx } from './OrderDetailSideBar.styles.js'
import PriceSection from './PriceSection.jsx'

export default function OrderDetailSideBar({
    readOnly = false,
    isEdit,
    open,
    setOpen,
    objectPrices,
    loadingObjectPrices,
    objectPricesError,
    warehousePrices,
    loadingWarehousePrices,
    objectPricesReady = true,
    warehousePricesReady = true,
    pricesHydrated = true,
    onReferencePricesChange,
    orderProducts = [],
    setOrderProducts,
    orderResources,
    form,
    setForm,
}) {
    const [editableSalePrices, setEditableSalePrices] = useState([])
    const [editablePurchasePrices, setEditablePurchasePrices] = useState([])

    const { data: delivery } = useContext(DeliveryContext)

    const activeWarehouses = orderResources?.warehouses ?? []
    const selectedWarehouse = form?.warehouse
    const warehouses = selectedWarehouse?.id != null &&
        !activeWarehouses.some((warehouse) => String(warehouse.id) === String(selectedWarehouse.id))
        ? [selectedWarehouse, ...activeWarehouses]
        : activeWarehouses
    const products = orderResources?.products ?? []

    const warehouseId = form?.warehouse?.id ?? form?.warehouse ?? null
    const constructionObjectId = getSalesObjectId(form)

    const productIdsKey = useMemo(() => {
        return orderProducts.map(getProductId).filter(Boolean).map(String).sort().join(',')
    }, [orderProducts])

    const totalSalePrice = useOrderTotals(orderProducts, editableSalePrices)
    const totalPurchasePrice = useOrderTotals(orderProducts, editablePurchasePrices)
    const totalDelivery =
        (Number(delivery?.delivery_cost) || 0) +
        (Number(delivery?.demurrage) || 0) -
        (Number(delivery?.delivery_compensation) || 0)

    const totalMargin = totalSalePrice - totalPurchasePrice - totalDelivery

    useEditablePrices({
        isEdit,
        products,
        orderProducts,
        objectId: constructionObjectId,
        prices: objectPrices,
        pricesReady: objectPricesReady,
        isHydrated: pricesHydrated,
        onReferencePricesChange,
        setEditablePrices: setEditableSalePrices,
        productIdsKey,
        setOrderProducts,
        priceSourceField: 'sale_price',
        orderProductPriceField: 'price_at_sale',
    })

    useEditablePrices({
        isEdit,
        products,
        orderProducts,
        objectId: warehouseId,
        prices: warehousePrices,
        pricesReady: warehousePricesReady,
        isHydrated: pricesHydrated,
        onReferencePricesChange,
        setEditablePrices: setEditablePurchasePrices,
        productIdsKey,
        setOrderProducts,
        priceSourceField: 'purchase_price',
        orderProductPriceField: 'price_at_purchase',
    })

    const handlePriceAtSaleChange = (id, value) =>
        handlePriceChange({
            id,
            value,
            editablePrices: editableSalePrices,
            setEditablePrices: setEditableSalePrices,
            setOrderProducts,
            priceType: 'price_at_sale',
        })

    const handlePriceAtPurchaseChange = (id, value) =>
        handlePriceChange({
            id,
            value,
            editablePrices: editablePurchasePrices,
            setEditablePrices: setEditablePurchasePrices,
            setOrderProducts,
            priceType: 'price_at_purchase',
        })

    return (
        <AppSidebar open={open} setOpen={setOpen}>
            <Box component="fieldset" sx={sx.section}>
                {productIdsKey && (!constructionObjectId || objectPricesError) && (
                    <Typography variant="caption" color="text.secondary">
                        {objectPricesError
                            ? 'Справочные цены объекта недоступны.'
                            : readOnly ? 'Объект не выбран.' : 'Объект не выбран. Укажите цены продажи вручную.'}
                    </Typography>
                )}
                <PriceSection
                    readOnly={readOnly}
                    title="ПРОДАЖА"
                    label="Цена продажи:"
                    loading={loadingObjectPrices}
                    prices={editableSalePrices}
                    total={totalSalePrice}
                    onChange={handlePriceAtSaleChange}
                />
            </Box>

            <Box component="fieldset" sx={sx.section}>
                <Typography variant="h6" sx={sx.title}>
                    ЗАКУПКА
                </Typography>

                <Divider sx={sx.divider} />

                <Autocomplete
                    size="small"
                    options={warehouses}
                    getOptionLabel={(option) => option?.name || ''}
                    isOptionEqualToValue={(option, value) => String(option.id) === String(value.id)}
                    value={form.warehouse || null}
                    onChange={(event, newValue) => {
                        setForm((prev) => ({
                            ...prev,
                            warehouse: newValue,
                        }))
                    }}
                    renderInput={(params) => <TextField {...params} label="Склад" />}
                    sx={sx.warehouseField}
                    disabled={readOnly}
                />

                <PriceSection
                    readOnly={readOnly}
                    label="Цена закупки:"
                    loading={loadingWarehousePrices}
                    prices={editablePurchasePrices}
                    total={totalPurchasePrice}
                    onChange={handlePriceAtPurchaseChange}
                />
            </Box>

            <Box component="fieldset" sx={sx.section}>
                <Typography variant="h6" sx={sx.title}>
                    ДОСТАВКА
                </Typography>

                <Divider sx={sx.divider} />

                <OrderDeliveryDetail readOnly={readOnly} />

                <Divider sx={sx.divider} />

                <Stack direction="row" alignItems="center" spacing={2}>
                    <Typography variant="body2" sx={sx.total}>
                        ИТОГО:
                    </Typography>

                    <Typography variant="body2" sx={sx.total}>
                        {totalDelivery.toLocaleString('ru-RU', {
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                        })}{' '}
                        руб.
                    </Typography>
                </Stack>
            </Box>

            <Box component="fieldset" sx={sx.section}>
                <Stack direction="row" alignItems="center" spacing={2}>
                    <Typography variant="body2" sx={sx.title} fontWeight={700}>
                        ИТОГ по заявке:
                    </Typography>

                    <Typography variant="body2" sx={totalMargin < 0 ? sx.negative : sx.title} fontWeight={700}>
                        {totalMargin.toLocaleString('ru-RU', {
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                        })}{' '}
                        руб.
                    </Typography>
                </Stack>
            </Box>
        </AppSidebar>
    )
}
