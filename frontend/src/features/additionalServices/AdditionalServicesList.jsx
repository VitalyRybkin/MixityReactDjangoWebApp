import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import {
    Box,
    Checkbox,
    Collapse,
    Divider,
    FormControl,
    InputLabel,
    MenuItem,
    Pagination,
    Select,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    TextField,
    Typography,
} from '@mui/material'

import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import AppSelectField from '../../components/AppSelectField.jsx'
import DateRangeFields from '../../components/DateRangeFields.jsx'
import FilterSummary from '../../components/FilterSummary.jsx'
import PageHeader from '../../components/PageHeader.jsx'
import DescriptionTableRow from '../../components/ui/DescriptionTableRow.jsx'
import ErrorState from '../../components/ui/ErrorState.jsx'
import RowTooltipsSwitch from '../../components/ui/RowTooltipsSwitch.jsx'
import AddAction from '../../components/ui/buttons/AddAction.jsx'
import ApplyAction from '../../components/ui/buttons/ApplyAction.jsx'
import DeleteAction from '../../components/ui/buttons/DeleteAction.jsx'
import DownloadAction from '../../components/ui/buttons/DownloadAction.jsx'
import ExpandAction from '../../components/ui/buttons/ExpandAction.jsx'
import ResetAction from '../../components/ui/buttons/ResetAction.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import ConfirmDialog from '../../components/ui/feedback/ConfirmDialog.jsx'
import { useExcelExport } from '../../hooks/useExcelExport.js'
import { useFilters } from '../../hooks/useFilters.js'
import { useRowTooltipsPreference } from '../../hooks/useRowTooltipsPreference.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { filteriSummarySx as sx } from '../../styles/filterSummary.styles.js'
import { formatDateYear } from '../../utils/DateTimeFormatting.js'
import { firstError } from '../../utils/apiError.js'
import { formatFilteringDate } from '../../utils/excelExport.js'
import { formatRubles } from '../../utils/formatRubles.js'
import { useGetCustomerContracts, useGetCustomerObjects, useGetCustomers } from '../customers/utils/customers.queries.js'

import { DIRECTIONS, INITIAL_FILTERS, localISODate, STATUS_OPTIONS, STATUSES } from './utils/additionalServices.constants.js'
import {
    useAdditionalServiceProviders,
    useAdditionalServices,
    useDeleteAdditionalService,
    useExportAdditionalServices,
} from './utils/additionalServices.queries.js'
import { exportAdditionalServicesToExcel } from './utils/exportAdditionalServices.js'

const PAGE_SIZE = 10
const STORAGE_KEY = 'additional_services_filters'

const headerCellSx = {
    fontWeight: 700,
    borderBottom: '1px solid rgba(255, 255, 255, 0.16)',
    backgroundColor: 'rgba(255, 255, 255, 0.08)',
}

const statusCellSx = {
    open: sx.filterSummaryValue,
    closed: { color: 'success.main' },
}

const toOptions = (record) => Object.entries(record).map(([value, label]) => ({ value, label }))

const selectedLabels = (selected, labels) => {
    if (!Array.isArray(selected) || selected.length === 0) return '-'
    return selected.map((value) => labels[value] || value).join(', ')
}

const getSelectedName = (items, id) => {
    if (!id) return '-'
    return items.find((item) => String(item.id) === String(id))?.name || '-'
}

const toContractOptions = (contracts) => contracts.map((contract) => ({
    id: contract.id,
    name: `№ ${contract.contract_number || contract.id}`,
}))

const isPageOutOfRange = (error) => error?.response?.status === 404

function MultiFilter({ id, label, value = [], choices, onChange }) {
    return (
        <FormControl fullWidth size="small" variant="outlined" sx={{ mt: 2 }}>
            <InputLabel id={`${id}-label`}>{label}</InputLabel>
            <Select
                labelId={`${id}-label`}
                id={id}
                label={label}
                variant="outlined"
                multiple
                value={Array.isArray(value) ? value : []}
                onChange={(event) => {
                    const next = event.target.value
                    onChange(typeof next === 'string' ? next.split(',') : next)
                }}
                renderValue={(selected) => (selected.length ? `${label}: ${selected.length}` : 'Все')}
            >
                {choices.map((choice) => (
                    <MenuItem key={choice.value} value={choice.value}>
                        <Checkbox size="small" checked={value.includes(choice.value)} />
                        {choice.label}
                    </MenuItem>
                ))}
            </Select>
        </FormControl>
    )
}

export default function AdditionalServicesList() {
    const navigate = useNavigate()
    const location = useLocation()
    const { hasPermission } = useAuth()

    const canAdd = hasPermission('additional_services.add_additionalservicerequest')
    const canDelete = hasPermission('additional_services.delete_additionalservicerequest')
    const canExport = hasPermission('additional_services.export_additionalservicerequest')

    const [page, setPage] = useState(1)
    const [initialDefaults] = useState(() => ({ ...INITIAL_FILTERS, dateTo: localISODate() }))
    const [filtersOpen, setFiltersOpen] = useState(false)
    const [tooltipsEnabled, setTooltipsEnabled] = useRowTooltipsPreference('additional_services')
    const [deleteTarget, setDeleteTarget] = useState(null)
    const [snackbar, setSnackbar] = useState({
        open: false,
        message: '',
        severity: 'success',
    })

    const { filters, draftFilters, applyFilters, resetFilters, handleDraftFilterChange, handleDateBlur } = useFilters(
        initialDefaults,
        STORAGE_KEY,
        { clampDateRange: true, refreshDateTo: true },
    )

    const fetchExport = useExportAdditionalServices()

    const { data: customers = [] } = useGetCustomers()
    const { data: customerObjects = [] } = useGetCustomerObjects(draftFilters.customerId)
    const { data: appliedObjects = [] } = useGetCustomerObjects(filters.customerId)
    const { data: customerContracts = [] } = useGetCustomerContracts(draftFilters.customerId)
    const { data: appliedContracts = [] } = useGetCustomerContracts(filters.customerId)
    const { data: carriers = [] } = useAdditionalServiceProviders()

    const listing = useAdditionalServices(filters, page)
    const deletion = useDeleteAdditionalService()

    const rows = listing.error ? [] : (listing.data?.results ?? [])
    const totalCount = listing.data?.count ?? 0
    const pageCount = Math.max(1, Math.ceil(totalCount / PAGE_SIZE))
    const isBusy = listing.isLoading || deletion.isPending

    useEffect(() => {
        if (page <= 1) return

        if (listing.data && page > pageCount) {
            setPage(pageCount)
        } else if (isPageOutOfRange(listing.error)) {
            setPage((current) => Math.max(1, current - 1))
        }
    }, [listing.data, listing.error, page, pageCount])

    const showSnackbar = (message, severity = 'success') => {
        setSnackbar({ open: true, message, severity })
    }

    const { runExport, isExporting, isExportInProgress } = useExcelExport({
        fetchRows: fetchExport,
        writeFile: exportAdditionalServicesToExcel,
        onEmpty: () => showSnackbar('Нет заявок для экспорта.', 'info'),
        onSuccess: (exportRows) => showSnackbar(`Экспортировано заявок: ${exportRows.length}`),
        onError: (error) =>
            showSnackbar(error?.response ? firstError(error) : 'Не удалось экспортировать заявки.', 'error'),
    })

    const handleExport = () => {
        if (isBusy || deleteTarget) return
        return runExport(filters)
    }

    const updateDraft = (field, value) => {
        if (isExportInProgress()) return
        handleDraftFilterChange(field, value)
        if (field === 'customerId') {
            handleDraftFilterChange('objectId', '')
            handleDraftFilterChange('rentalContractId', '')
        }
    }

    const handleFilterDateBlur = (field) => {
        if (isExportInProgress()) return
        handleDateBlur(field)
    }

    const handleApplyFilters = (event) => {
        event.preventDefault()
        if (isBusy || isExportInProgress()) return
        setPage(1)
        applyFilters()
        setFiltersOpen(false)
    }

    const handleResetFilters = () => {
        if (deletion.isPending || isExportInProgress()) return
        setPage(1)
        resetFilters()
    }

    const handleConfirmDelete = async () => {
        if (!deleteTarget || deletion.isPending || isExportInProgress()) return

        const nextPage = Math.min(page, Math.max(1, Math.ceil((totalCount - 1) / PAGE_SIZE)))

        try {
            await deletion.mutateAsync(deleteTarget.id)
        } catch (error) {
            showSnackbar(firstError(error) || 'Не удалось удалить заявку.', 'error')
            return
        }

        setDeleteTarget(null)

        if (nextPage < page) {
            setPage(nextPage)
            return
        }

        try {
            await listing.refetch({ throwOnError: true })
        } catch {
            showSnackbar('Заявка удалена, но не удалось обновить список.', 'warning')
        }
    }

    const fromDate = filters.dateFrom ? formatFilteringDate(filters.dateFrom, false) : ''
    const toDate = filters.dateTo ? formatFilteringDate(filters.dateTo, true) : ''

    const dateStr =
        fromDate && toDate
            ? filters.dateFrom === filters.dateTo
                ? toDate
                : `${fromDate}–${toDate}`
            : fromDate || toDate || 'Все даты'

    const summaryItems = [
        {
            key: 'customer',
            label: 'Контрагент',
            value: getSelectedName(customers, filters.customerId),
        },
        {
            key: 'object',
            label: 'Объект',
            value: getSelectedName(appliedObjects, filters.objectId),
        },
        {
            key: 'status',
            label: 'Статус',
            value: STATUSES[filters.status] || '-',
        },
        {
            key: 'direction',
            label: 'Направление',
            value: selectedLabels(filters.directions, DIRECTIONS),
        },
        ...(filters.carrierId
            ? [{ key: 'carrier', label: 'Перевозчик', value: getSelectedName(carriers, filters.carrierId) }]
            : []),
        ...(filters.rentalContractId
            ? [{
                  key: 'contract',
                  label: 'Договор аренды',
                  value: getSelectedName(toContractOptions(appliedContracts), filters.rentalContractId),
              }]
            : []),
        ...(filters.itemName ? [{ key: 'itemName', label: 'Наименование услуги', value: filters.itemName }] : []),
    ]

    return (
        <Box sx={sx.page}>
            <Box inert={isExporting}>
                <AppBreadcrumbs />
            </Box>

            <PageHeader
                title="Дополнительные услуги"
                actions={
                    <>
                        <RowTooltipsSwitch checked={tooltipsEnabled} onChange={setTooltipsEnabled} />
                        {canExport && (
                            <DownloadAction
                                title="Экспорт в Excel"
                                onClick={handleExport}
                                disabled={isBusy || isExporting || Boolean(deleteTarget)}
                                loading={isExporting || listing.isLoading}
                            />
                        )}
                        {canAdd && (
                            <AddAction
                                onClick={() => {
                                    if (isExportInProgress()) return
                                    navigate('/additional-services/create', {
                                        state: { from: location.pathname },
                                    })
                                }}
                                disabled={isBusy || isExporting}
                                loading={listing.isLoading}
                            />
                        )}
                    </>
                }
            />

            <Divider />

            <FilterSummary
                dateStr={dateStr}
                leading={
                    <ExpandAction
                        open={filtersOpen}
                        aria-expanded={filtersOpen}
                        aria-controls="additional-service-filters"
                        disabled={isExporting}
                        onClick={() => {
                            if (isExportInProgress()) return
                            setFiltersOpen((previous) => !previous)
                        }}
                    />
                }
                trailing={<ResetAction onClick={handleResetFilters} disabled={isBusy || isExporting} loading={isBusy} />}
                items={summaryItems}
            />

            <Collapse component="form" id="additional-service-filters" onSubmit={handleApplyFilters} in={filtersOpen} inert={isExporting}>
                <Box sx={sx.filters}>
                    <DateRangeFields
                        filters={draftFilters}
                        onChange={updateDraft}
                        onDateBlur={handleFilterDateBlur}
                        fromId="as-date-from"
                        toId="as-date-to"
                    />

                    <Box sx={sx.filterColumn}>
                        <AppSelectField
                            id="as-customer"
                            label="Контрагент"
                            value={draftFilters.customerId}
                            options={customers}
                            onChange={(value) => updateDraft('customerId', value)}
                            searchable
                            fullWidth
                        />
                        <AppSelectField
                            id="as-object"
                            label="Объект"
                            value={draftFilters.objectId}
                            options={customerObjects}
                            onChange={(value) => updateDraft('objectId', value)}
                            disabled={!draftFilters.customerId}
                            searchable
                            fullWidth
                        />
                    </Box>

                    <Box sx={sx.filterColumn}>
                        <AppSelectField
                            id="as-status"
                            label="Статус"
                            value={draftFilters.status}
                            options={STATUS_OPTIONS}
                            onChange={(value) => updateDraft('status', value)}
                            fullWidth
                        />

                        <MultiFilter
                            id="as-direction"
                            label="Направление"
                            value={draftFilters.directions}
                            choices={toOptions(DIRECTIONS)}
                            onChange={(value) => updateDraft('directions', value)}
                        />
                    </Box>
                </Box>

                <Box sx={sx.filters}>
                    <Box sx={sx.filterColumn}>
                        <AppSelectField
                            id="as-carrier"
                            label="Перевозчик"
                            value={draftFilters.carrierId}
                            options={carriers}
                            onChange={(value) => updateDraft('carrierId', value)}
                            searchable
                            fullWidth
                        />
                    </Box>
                    <Box sx={sx.filterColumn}>
                        <AppSelectField
                            id="as-contract"
                            label="Договор аренды"
                            value={draftFilters.rentalContractId}
                            options={toContractOptions(customerContracts)}
                            onChange={(value) => updateDraft('rentalContractId', value)}
                            disabled={!draftFilters.customerId}
                            searchable
                            fullWidth
                        />
                    </Box>
                    <Box sx={sx.filterColumn}>
                        <TextField
                            label="Наименование услуги"
                            size="small"
                            margin="normal"
                            fullWidth
                            value={draftFilters.itemName}
                            onChange={(event) => updateDraft('itemName', event.target.value)}
                        />
                    </Box>
                </Box>

                <Box sx={sx.actions}>
                    <ApplyAction onClick={(event) => event.currentTarget.form.requestSubmit()} sx={sx.applyButton} disabled={isBusy} loading={isBusy} />
                </Box>
            </Collapse>

            <Divider sx={sx.tableDivider} />

            {listing.error && !(page > 1 && isPageOutOfRange(listing.error)) && (
                <ErrorState
                    error={listing.error}
                    onRetry={() => {
                        if (isExportInProgress()) return
                        return listing.refetch()
                    }}
                    loading={listing.isFetching || isExporting}
                />
            )}

            <TableContainer>
                <Table size="small">
                    <TableHead>
                        <TableRow>
                            <TableCell sx={headerCellSx}>№</TableCell>
                            <TableCell sx={headerCellSx}>Дата</TableCell>
                            <TableCell sx={headerCellSx}>Направление</TableCell>
                            <TableCell sx={headerCellSx}>Контрагент</TableCell>
                            <TableCell sx={headerCellSx}>Объект</TableCell>
                            <TableCell sx={headerCellSx}>Перевозчик</TableCell>
                            <TableCell sx={headerCellSx}>Статус</TableCell>
                            <TableCell sx={headerCellSx}>Перевыставлено</TableCell>
                            <TableCell sx={headerCellSx} align="right">
                                Действия
                            </TableCell>
                        </TableRow>
                    </TableHead>

                    <TableBody>
                        {rows.map((request) => (
                            <DescriptionTableRow
                                key={request.id}
                                description={request.description}
                                objectTooltip={request.object_name || 'Название объекта не указано'}
                                tooltipsEnabled={tooltipsEnabled}
                                hover={!isExporting}
                                onClick={() => {
                                    if (isExportInProgress()) return
                                    navigate(`/additional-services/${request.id}`)
                                }}
                                sx={{ cursor: isExporting ? 'default' : 'pointer' }}
                            >
                                <TableCell>{request.id}</TableCell>
                                <TableCell>{formatDateYear(request.service_date)}</TableCell>
                                <TableCell>{DIRECTIONS[request.direction] || request.direction}</TableCell>
                                <TableCell>
                                    {request.customer_name || (request.customer ? `№ ${request.customer}` : '—')}
                                </TableCell>
                                <TableCell data-row-tooltip-object>
                                    {request.object_name ||
                                        (request.construction_object ? `№ ${request.construction_object}` : '—')}
                                </TableCell>
                                <TableCell>
                                    {request.carrier_name || (request.carrier ? `№ ${request.carrier}` : '—')}
                                </TableCell>
                                <TableCell sx={statusCellSx[request.status]}>
                                    {STATUSES[request.status] || request.status}
                                </TableCell>
                                <TableCell sx={{ whiteSpace: 'nowrap' }}>
                                    {formatRubles(request.totals?.charge)}
                                </TableCell>
                                <TableCell data-row-tooltip-excluded align="right" onClick={(event) => event.stopPropagation()}>
                                    {canDelete && (
                                        <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 2 }}>
                                            <DeleteAction
                                                disabled={isExporting}
                                                loading={deletion.isPending && deleteTarget?.id === request.id}
                                                onClick={(event) => {
                                                    event.stopPropagation()
                                                    if (isExportInProgress()) return
                                                    setDeleteTarget(request)
                                                }}
                                            />
                                        </Box>
                                    )}
                                </TableCell>
                            </DescriptionTableRow>
                        ))}
                    </TableBody>
                </Table>
            </TableContainer>

            {!listing.isLoading && !listing.error && rows.length === 0 && (
                <Typography color="text.secondary" textAlign="center" sx={{ my: 2 }}>
                    Заявки не найдены.
                </Typography>
            )}

            <Box sx={{ display: 'flex', justifyContent: 'center', mt: 2 }}>
                <Pagination
                    page={page}
                    count={pageCount}
                    onChange={(_, value) => {
                        if (isExportInProgress()) return
                        setPage(value)
                    }}
                    disabled={listing.isFetching || deletion.isPending || isExporting}
                />
            </Box>

            <ConfirmDialog
                open={Boolean(deleteTarget)}
                title="Удалить заявку?"
                text={deleteTarget ? `Заявка №${deleteTarget.id} будет удалена без возможности восстановления.` : ''}
                confirmText="Удалить"
                cancelText="Отмена"
                onClose={() => setDeleteTarget(null)}
                onConfirm={handleConfirmDelete}
                loading={deletion.isPending}
            />

            <AppSnackbar
                open={snackbar.open}
                message={snackbar.message}
                severity={snackbar.severity}
                onClose={() => setSnackbar((previous) => ({ ...previous, open: false }))}
            />
        </Box>
    )
}
