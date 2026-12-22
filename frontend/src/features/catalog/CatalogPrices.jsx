import React, { useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'

import { Box, CircularProgress, Divider, Typography } from '@mui/material'

import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { useGetCustomers } from '../customers/utils/customers.queries.js'
import { useGetWarehouses } from '../warehouses/utils/stocks.queries.js'

import { catalogProductSx as sx } from './CatalogPrices.styles.js'
import PriceDialog from './PriceDialog.jsx'
import PriceHistory from './PriceHistory.jsx'
import PriceSidebar from './PriceSidebar.jsx'
import {
    useCreatePurchasePrice,
    useCreateSalesPrice,
    useDeletePurchasePrice,
    useDeleteSalesPrice,
    useGetProduct,
    useGetPurchasePrices,
    useGetSalesPrices,
    useUpdatePurchasePrice,
    useUpdateSalesPrice,
} from './utils/catalog.queries.js'
import { byName } from './utils/priceObjects.js'

export default function CatalogPrices() {
    const { id } = useParams()
    const { hasPermission } = useAuth()
    const canViewSales =
        hasPermission(PERMISSIONS.salesPrices.view) &&
        hasPermission(PERMISSIONS.customers.view) &&
        hasPermission(PERMISSIONS.constructionObjects.view)

    const [selected, setSelection] = useState(null)
    const selection = selected?.type === 'sale' && !canViewSales ? null : selected
    const isSale = selection?.type === 'sale'
    const canAdd = !isSale || hasPermission(PERMISSIONS.salesPrices.add)
    const canChange = !isSale || hasPermission(PERMISSIONS.salesPrices.change)
    const canDelete = !isSale || hasPermission(PERMISSIONS.salesPrices.delete)
    const [page, setPage] = useState(1)

    const [dialogOpen, setDialogOpen] = useState(false)
    const [editingPrice, setEditingPrice] = useState(null)

    const { data: product, error: productError, isPending: loadingProduct } = useGetProduct(id)
    const {
        data: customers = [],
        isLoading: loadingCustomers,
        isError: customersError,
    } = useGetCustomers({ enabled: canViewSales })
    const { data: warehouses = [], isPending: loadingWarehouses } = useGetWarehouses()

    const objectId = isSale ? selection.entity.id : null
    const warehouseId = selection?.type === 'purchase' ? selection.entity.id : null

    const salesQuery = useGetSalesPrices(id, objectId, page)
    const purchaseQuery = useGetPurchasePrices(id, warehouseId, page)

    const createSalesPrice = useCreateSalesPrice(id)
    const updateSalesPrice = useUpdateSalesPrice(id)
    const deleteSalesPrice = useDeleteSalesPrice(id)

    const createPurchasePrice = useCreatePurchasePrice(id)
    const updatePurchasePrice = useUpdatePurchasePrice(id)
    const deletePurchasePrice = useDeletePurchasePrice(id)

    const activeQuery = isSale ? salesQuery : purchaseQuery

    // A removed last price can leave us on a page the API no longer serves.
    useEffect(() => {
        if (page > 1 && activeQuery.error?.response?.status === 404) {
            setPage((current) => Math.max(1, current - 1))
        }
    }, [page, activeQuery.error])
    const createMutation = isSale ? createSalesPrice : createPurchasePrice
    const updateMutation = isSale ? updateSalesPrice : updatePurchasePrice
    const deleteMutation = isSale ? deleteSalesPrice : deletePurchasePrice

    const [snackbar, setSnackbar] = useState({
        open: false,
        message: '',
        severity: 'success',
    })

    const sortedCustomers = useMemo(() => [...customers].sort(byName), [customers])

    const showSnackbar = (message, severity = 'success') => {
        setSnackbar({
            open: true,
            message,
            severity,
        })
    }

    const handleSelect = (nextSelection) => {
        setSelection(nextSelection)
        setPage(1)
        setEditingPrice(null)
        setDialogOpen(false)
    }

    const handleAdd = () => {
        if (!selection) {
            return
        }

        setEditingPrice(null)
        setDialogOpen(true)
    }

    const handleEdit = (price) => {
        setEditingPrice(price)
        setDialogOpen(true)
    }

    const handleCloseDialog = () => {
        setDialogOpen(false)
        setEditingPrice(null)
    }

    const handlePriceSaved = (created) => {
        const message = editingPrice ? 'Цена изменена' : 'Цена добавлена'

        if (isSale && !editingPrice) {
            handleSelect({ type: 'sale', customer: created.customer, entity: created.construction_object })
        } else {
            handleCloseDialog()
        }
        showSnackbar(message)
    }

    const handlePriceDeleted = () => {
        // If the current page contained only this entry, return to the previous page.
        const count = activeQuery.data?.count
        if (page > 1 && Number.isInteger(count) && Math.ceil(Math.max(0, count - 1) / 10) < page) {
            setPage((current) => Math.max(1, current - 1))
        }
        handleCloseDialog()
        showSnackbar('Цена удалена')
    }

    const handlePriceError = (message) => {
        showSnackbar(message || 'Не удалось выполнить операцию', 'error')
    }

    if (productError) {
        return (
            <Box sx={sx.page}>
                <AppSnackbar open severity="error" message="Не удалось загрузить товар" />
            </Box>
        )
    }

    return (
        <Box sx={sx.page}>
            <AppBreadcrumbs dynamicLabels={product ? { id: product.name } : {}} />

            <Typography variant="h4" sx={sx.title}>
                История цен{product ? ` — ${product.name}` : ''}
            </Typography>

            <Divider sx={sx.divider} />

            {loadingProduct || loadingCustomers || loadingWarehouses ? (
                <Box sx={sx.loading}>
                    <CircularProgress />
                </Box>
            ) : (
                <Box sx={sx.layout}>
                    <PriceSidebar
                        productId={id}
                        canViewSales={canViewSales}
                        customersError={customersError}
                        customers={sortedCustomers}
                        warehouses={warehouses}
                        selection={selection}
                        onSelect={handleSelect}
                    />

                    <PriceHistory
                        selection={selection}
                        canViewSales={canViewSales}
                        data={activeQuery.data}
                        loading={activeQuery.isFetching}
                        error={activeQuery.error}
                        page={page}
                        onPageChange={setPage}
                        onAdd={canAdd ? handleAdd : null}
                        onEdit={canChange || canDelete ? handleEdit : null}
                    />
                </Box>
            )}

            <PriceDialog
                open={dialogOpen}
                selection={selection}
                customers={sortedCustomers}
                canSave={editingPrice ? canChange : canAdd}
                canDelete={canDelete}
                product={product}
                price={editingPrice}
                createMutation={createMutation}
                updateMutation={updateMutation}
                deleteMutation={deleteMutation}
                onClose={handleCloseDialog}
                onSuccess={handlePriceSaved}
                onDeleted={handlePriceDeleted}
                onError={handlePriceError}
            />

            <AppSnackbar
                open={snackbar.open}
                message={snackbar.message}
                severity={snackbar.severity}
                onClose={() =>
                    setSnackbar((prev) => ({
                        ...prev,
                        open: false,
                    }))
                }
            />
        </Box>
    )
}
