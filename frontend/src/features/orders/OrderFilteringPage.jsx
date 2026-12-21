import { useCallback, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { Box, Checkbox, Divider, FormControlLabel } from '@mui/material'
import { DataGrid } from '@mui/x-data-grid'

import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import AppSelectField from '../../components/AppSelectField.jsx'
import DateRangeFields from '../../components/DateRangeFields.jsx'
import PageHeader from '../../components/PageHeader.jsx'
import ApplyAction from '../../components/ui/buttons/ApplyAction.jsx'
import DownloadAction from '../../components/ui/buttons/DownloadAction.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import { useFileUpload } from '../../hooks/useUploadFile.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import CustomPagination from '../../pages/components/CustomPagination.jsx'
import { exportOrdersToExcel } from '../../pages/utils/exportOrders.js'
import { formatDate } from '../../pages/utils/orders.date-filters.js'
import { localeText } from '../../utils/localeDataGridText.js'

import { orderFilteringPageSx as sx } from './OrderFilteringPage.styles.js'
import { useOrdersFilters } from './hooks/useOrdersFilters.js'
import { useViewUpd } from './hooks/useViewUpd.js'
import { getFilterGridOrderColumns } from './utils/filtering_order.columns.jsx'
import { fetchExportOrders, useGetOrderResources, useGetOrders, useUploadUpd } from './utils/orders.queries.js'

const STORAGE_KEY = 'searching_orders_cache'

const today = formatDate(new Date())

const initialDefaults = {
    dateFrom: today,
    dateTo: today,
    customerId: '',
    warehouseId: '',
    samples: false,
    no_upd: false,
    productId: '',
    selectedPreset: null,
}

export default function OrderFilteringPage() {
    const navigate = useNavigate()
    const { hasPermission } = useAuth()

    const canChangeOrders = hasPermission(PERMISSIONS.orders.change)

    const handleOpenOrder = (id) => {
        navigate(canChangeOrders ? `/orders/${id}/edit` : `/orders/${id}`)
    }
    const location = useLocation()
    const entity = location.state?.entity

    const { data: orderResources } = useGetOrderResources()
    const customers = Array.isArray(orderResources?.customers)
        ? orderResources.customers.map(({ id, name }) => ({ id, name }))
        : []
    const warehouses = orderResources?.warehouses ?? []
    const products = orderResources?.products ?? []
    const uploadUpd = useUploadUpd()

    const { formattedFilters, draftFilters, applyFilters, handleDraftFilterChange, handleDateBlur } = useOrdersFilters(
        STORAGE_KEY,
        initialDefaults,
    )

    const productValue = products.some((product) => product.id === draftFilters.productId) ? draftFilters.productId : ''

    const [snackbar, setSnackbar] = useState({
        open: false,
        message: '',
        severity: 'success',
    })

    const { data: orders, isPending: loadingOrders } = useGetOrders(formattedFilters)
    const [isDownloading, setIsDownloading] = useState(false)
    const exportInFlightRef = useRef(false)

    const showSnackbar = useCallback((message, severity = 'success') => {
        setSnackbar({
            open: true,
            message,
            severity,
        })
    }, [])

    const handleUploadUpd = useFileUpload(uploadUpd, showSnackbar, {
        successMessage: 'УПД успешно загружен.',
        deleteSuccessMessage: 'УПД успешно удалён.',
        errorMessage: 'Не удалось изменить УПД.',
    })

    const handleViewUpd = useViewUpd(showSnackbar)

    const columns = useMemo(
        () =>
            getFilterGridOrderColumns({
                onUploadUpd: handleUploadUpd,
                onViewUpd: handleViewUpd,
            }),
        [handleUploadUpd, handleViewUpd],
    )

    const handleExport = async () => {
        if (exportInFlightRef.current) return
        exportInFlightRef.current = true
        setIsDownloading(true)
        // Capture a single immutable export context. Applying another filter
        // must not change either the dataset or its filename mid-request.
        const exportFilters = { ...formattedFilters }
        const exportWarehouses = [...warehouses]
        try {
            const exportOrders = await fetchExportOrders(exportFilters)

            if (!exportOrders.length) {
                showSnackbar('Нет заявок для экспорта.', 'info')
                return
            }

            await exportOrdersToExcel(exportOrders, exportFilters, exportWarehouses)
        } catch {
            showSnackbar('Ошибка при экспорте.', 'error')
        } finally {
            exportInFlightRef.current = false
            setIsDownloading(false)
        }
    }

    return (
        <Box sx={sx.page}>
            <AppBreadcrumbs dynamicLabels={entity ? { id: entity.name } : {}} />

            <PageHeader
                title="Поиск заявок"
                actions={
                    hasPermission(PERMISSIONS.orders.export) ? (
                        <DownloadAction
                            title="Экспорт в Excel"
                            onClick={handleExport}
                            disabled={isDownloading || loadingOrders}
                            loading={isDownloading || loadingOrders}
                        />
                    ) : null
                }
            />

            <Divider />

            <Box sx={sx.filters}>
                <DateRangeFields
                    filters={draftFilters}
                    onChange={handleDraftFilterChange}
                    onDateBlur={handleDateBlur}
                    fromId="orders-date-from"
                    toId="orders-date-to"
                />

                <Box sx={sx.filterColumn}>
                    <AppSelectField
                        id="orders-customer"
                        label="Контрагент"
                        value={draftFilters.customerId}
                        options={customers}
                        onChange={(value) => handleDraftFilterChange('customerId', value)}
                        disabled={!customers.length}
                        fullWidth
                    />

                    <AppSelectField
                        id="orders-warehouse"
                        label="Склад"
                        value={draftFilters.warehouseId}
                        options={warehouses}
                        onChange={(value) => handleDraftFilterChange('warehouseId', value)}
                        fullWidth
                    />
                </Box>

                <Box sx={sx.filterColumn}>
                    <AppSelectField
                        id="orders-product"
                        label="Продукция"
                        value={productValue}
                        options={products}
                        onChange={(value) => handleDraftFilterChange('productId', value)}
                        fullWidth
                    />

                    <Box sx={sx.checkboxGroup}>
                        <FormControlLabel
                            control={
                                <Checkbox
                                    size="small"
                                    checked={draftFilters.samples === true}
                                    onChange={(event) => handleDraftFilterChange('samples', event.target.checked)}
                                />
                            }
                            label="Образцы"
                            slotProps={sx.checkboxLabel}
                        />

                        <FormControlLabel
                            control={
                                <Checkbox
                                    size="small"
                                    checked={draftFilters.no_upd === true}
                                    onChange={(event) => handleDraftFilterChange('no_upd', event.target.checked)}
                                />
                            }
                            label="Без УПД"
                            slotProps={sx.checkboxLabel}
                        />
                    </Box>
                </Box>
            </Box>

            <Box sx={sx.actions}>
                <ApplyAction onClick={applyFilters} loading={loadingOrders} sx={sx.applyButton} />
            </Box>

            <Divider sx={sx.tableDivider} />

            <DataGrid
                rows={orders ?? []}
                columns={columns}
                loading={loadingOrders}
                getRowId={(row) => row.id}
                disableRowSelectionOnClick
                pageSizeOptions={[10, 25, 50]}
                initialState={{
                    pagination: {
                        paginationModel: {
                            pageSize: 10,
                            page: 0,
                        },
                    },
                }}
                localeText={localeText}
                slots={{ pagination: CustomPagination }}
                onRowClick={(params) => handleOpenOrder(params.row.id)}
                sx={sx.dataGrid}
            />

            <AppSnackbar
                open={snackbar.open}
                message={snackbar.message}
                severity={snackbar.severity}
                onClose={() => setSnackbar((prev) => ({ ...prev, open: false }))}
            />
        </Box>
    )
}
