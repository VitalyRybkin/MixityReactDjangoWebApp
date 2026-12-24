import React, { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import {
    Box,
    Collapse,
    Divider,
    Pagination,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
} from '@mui/material'

import { useQueryClient } from '@tanstack/react-query'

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
import PrintAction from '../../components/ui/buttons/PrintAction.jsx'
import ResetAction from '../../components/ui/buttons/ResetAction.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import ConfirmDialog from '../../components/ui/feedback/ConfirmDialog.jsx'
import { useFilters } from '../../hooks/useFilters.js'
import { useRowTooltipsPreference } from '../../hooks/useRowTooltipsPreference.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { formatFilteringDate } from '../../utils/excelExport.js'
import { formatDate } from '../../pages/utils/orders.date-filters.js'
import { filteriSummarySx as sx } from '../../styles/filterSummary.styles.js'
import { formatDateYear } from '../../utils/DateTimeFormatting.js'
import { firstError } from '../../utils/apiError.js'
import { formatRubles } from '../../utils/formatRubles.js'
import { useGetCustomerObjects, useGetCustomers } from '../customers/utils/customers.queries.js'

import RepairAgreementPrintDialog from './RepairAgreementPrintDialog.jsx'
import RepairClosingFilesMenu from './components/RepairClosingFilesMenu.jsx'
import { exportRequestsToExcel } from './utils/exportRequests.js'
import {
    fetchRepairRequestDetail,
    isRepairRequestsPageOutOfRange,
    repairRequestsKeys,
    useDeleteRepairRequest,
    useExportRequests,
    useGetRepairCompanies,
    useGetRepairRequests,
} from './utils/repair.queries.js'
import {
    getRepairScenarioLabel,
    isRepairAgreementEligible,
    repairLogisticsFilterOptions,
} from './utils/repair.request.presentation.js'
import { locationOptions, statusOptions } from './utils/request.form.constants.js'
import { viewClosingFile } from './utils/viewClosingFile.js'

const PAGE_SIZE = 10
const STORAGE_KEY = 'repair_requests_filters'

const createDefaults = () => {
    const today = formatDate(new Date())

    return {
        dateFrom: today,
        dateTo: today,
        customerId: '',
        objectId: '',
        status: '',
        location: '',
        logisticsType: '',
        repairCompanyId: '',
    }
}

const headerCellSx = {
    fontWeight: 700,
    borderBottom: '1px solid rgba(255, 255, 255, 0.16)',
    backgroundColor: 'rgba(255, 255, 255, 0.08)',
}

const dateHeaderSx = { ...headerCellSx, width: '6rem', whiteSpace: 'nowrap' }
const formatExpense = (value) => formatRubles(value ?? '0.00').replace('.', ',')
const amountCellSx = { whiteSpace: 'nowrap' }
const statusCellSx = {
    open: sx.filterSummaryValue,
    closed: { color: 'success.main' },
}

export default function RepairRequestListPage() {
    const [initialDefaults] = useState(createDefaults)
    const navigate = useNavigate()
    const queryClient = useQueryClient()
    const { hasPermission } = useAuth()
    const canAdd = hasPermission(PERMISSIONS.repairRequests.add)
    const canDelete = hasPermission(PERMISSIONS.repairRequests.delete)
    const canExport = hasPermission(PERMISSIONS.repairRequests.export)
    const canPrint = hasPermission(PERMISSIONS.repairRequests.printClaim)
    const location = useLocation()
    const entity = location.state?.entity
    const [page, setPage] = useState(1)
    const [filtersOpen, setFiltersOpen] = useState(false)
    const [tooltipsEnabled, setTooltipsEnabled] = useRowTooltipsPreference('repairs')
    const [deleteTarget, setDeleteTarget] = useState(null)
    const [agreementRequest, setAgreementRequest] = useState(null)
    const [loadingAgreementId, setLoadingAgreementId] = useState(null)
    const agreementLoading = useRef(false)

    const { data: customers = [] } = useGetCustomers()
    const { data: repairCompanies = [] } = useGetRepairCompanies()
    const deleteRepairRequest = useDeleteRepairRequest()

    const [snackbar, setSnackbar] = useState({
        open: false,
        message: '',
        severity: 'success',
    })

    const showSnackbar = (message, severity = 'success') => {
        setSnackbar({
            open: true,
            message,
            severity,
        })
    }

    const { filters, draftFilters, applyFilters, resetFilters, handleDraftFilterChange, handleDateBlur } = useFilters(
        initialDefaults,
        STORAGE_KEY,
        { clampDateRange: true, refreshDateTo: true },
    )

    const fetchExport = useExportRequests()
    const exportInProgress = useRef(false)
    const [isExporting, setIsExporting] = useState(false)

    const { data: customerObjects = [] } = useGetCustomerObjects(draftFilters.customerId)
    const {
        data: repairRequests,
        isLoading: loadingRepairRequests,
        error: requestsError,
        refetch: refetchRequests,
    } = useGetRepairRequests({
        ...filters,
        page,
    })

    const rows = requestsError ? [] : (repairRequests?.results ?? [])
    const totalCount = repairRequests?.count ?? 0

    const pageCount = Math.max(1, Math.ceil(totalCount / PAGE_SIZE))

    useEffect(() => {
        if (page <= 1) return
        if (repairRequests && page > pageCount) {
            setPage(pageCount)
        } else if (isRepairRequestsPageOutOfRange(requestsError)) {
            // A concurrent deletion can invalidate a page before its new count
            // is available. Step back until a valid page supplies that count.
            setPage((current) => Math.max(1, current - 1))
        }
    }, [page, pageCount, repairRequests, requestsError])

    // Ignore changes from controls that have already dispatched an event
    // while an export is starting, before React has painted the disabled state.
    const handleFilterChange = (field, value) => {
        if (exportInProgress.current) return
        handleDraftFilterChange(field, value)
    }

    const handleFilterDateBlur = (field) => {
        if (exportInProgress.current) return
        handleDateBlur(field)
    }

    const handleCustomerChange = (value) => {
        if (exportInProgress.current) return
        handleFilterChange('customerId', value)
        handleFilterChange('objectId', '')
    }

    const toSelectOptions = (options) =>
        Object.entries(options).map(([id, name]) => ({
            id,
            name,
        }))

    const handleRepairCompanyChange = (value) => {
        handleFilterChange('repairCompanyId', value)
    }

    const handleApplyFilters = (event) => {
        event.preventDefault()
        if (exportInProgress.current || loadingRepairRequests || deleteRepairRequest.isPending) return
        setPage(1)
        applyFilters()
        setFiltersOpen(false)
    }

    const handleResetFilters = () => {
        if (exportInProgress.current) return
        setPage(1)
        resetFilters()
    }
    const handleDeleteClick = (event, request) => {
        event.stopPropagation()
        if (!canDelete || exportInProgress.current) return
        setDeleteTarget(request)
    }

    const handleConfirmDelete = async () => {
        if (!canDelete || !deleteTarget || deleteRepairRequest.isPending || exportInProgress.current) {
            return
        }

        const nextPage = Math.min(page, Math.max(1, Math.ceil((totalCount - 1) / PAGE_SIZE)))

        try {
            await deleteRepairRequest.mutateAsync(deleteTarget.id)
        } catch (error) {
            showSnackbar(firstError(error), 'error')
            return
        }

        setDeleteTarget(null)

        if (nextPage < page) {
            setPage((current) => Math.min(current, nextPage))
            return
        }

        try {
            await refetchRequests({ throwOnError: true })
        } catch {
            showSnackbar('Заявка удалена, но не удалось обновить список.', 'warning')
        }
    }

    const handleCancelDelete = () => {
        if (exportInProgress.current) return
        setDeleteTarget(null)
    }

    const handlePrintClaim = async (event, request) => {
        event.stopPropagation()
        if (
            !canPrint ||
            !isRepairAgreementEligible(request) ||
            exportInProgress.current ||
            agreementLoading.current
        ) {
            return
        }

        agreementLoading.current = true
        setLoadingAgreementId(request.id)
        try {
            const detail = await queryClient.fetchQuery({
                queryKey: repairRequestsKeys.detail(request.id),
                queryFn: () => fetchRepairRequestDetail(request.id),
                staleTime: 0,
            })
            if (exportInProgress.current) return
            if (!isRepairAgreementEligible(detail)) {
                showSnackbar('Сумма возмещения должна быть больше нуля.', 'warning')
                void queryClient.invalidateQueries({ queryKey: repairRequestsKeys.lists() })
                return
            }
            setAgreementRequest(detail)
        } catch (error) {
            showSnackbar(firstError(error), 'error')
        } finally {
            agreementLoading.current = false
            setLoadingAgreementId(null)
        }
    }
    const startPeriod = formatFilteringDate(filters.dateFrom, false)
    const endPeriod = formatFilteringDate(filters.dateTo, true)

    const dateStr = filters.dateFrom === filters.dateTo ? endPeriod : `${startPeriod}-${endPeriod}`

    const executorName = repairCompanies.find((company) => company.id === filters.repairCompanyId)?.name
    const customerInputValue = Array.isArray(customers)
        ? customers.find((customer) => customer.id === filters.customerId)?.name || '-'
        : '-'

    const objectInputValue = Array.isArray(customerObjects)
        ? customerObjects.find((object) => object.id === filters.objectId)?.name || '-'
        : '-'
    const locationInputValue = locationOptions[filters.location] || '-'
    const logisticsInputValue = repairLogisticsFilterOptions[filters.logisticsType] || '-'
    const statusInputValue = statusOptions[filters.status] || '-'

    const handleExport = async () => {
        if (!canExport || exportInProgress.current) return

        exportInProgress.current = true
        setIsExporting(true)

        try {
            const exportFilters = structuredClone(filters)
            const data = await fetchExport(exportFilters)

            const exportRequests = Array.isArray(data) ? data : Array.isArray(data?.results) ? data.results : []

            if (!exportRequests.length) {
                showSnackbar('Нет заявок для экспорта.', 'info')
                return
            }

            await exportRequestsToExcel(exportRequests, exportFilters)

            showSnackbar(`Экспортировано заявок: ${exportRequests.length}`, 'success')
        } catch (error) {
            console.error('Ошибка экспорта заявок:', error)
            showSnackbar('Ошибка при экспорте заявок.', 'error')
        } finally {
            exportInProgress.current = false
            setIsExporting(false)
        }
    }

    return (
        <Box sx={sx.page}>
            <Box sx={{ pointerEvents: isExporting ? 'none' : 'auto' }} aria-disabled={isExporting}>
                <AppBreadcrumbs dynamicLabels={entity ? { id: entity.name } : {}} />
            </Box>

            <PageHeader
                title="Ремонт"
                actions={
                    <>
                        <RowTooltipsSwitch checked={tooltipsEnabled} onChange={setTooltipsEnabled} />
                        {canExport && (
                            <DownloadAction
                                title="Экспорт в Excel"
                                onClick={handleExport}
                                disabled={loadingRepairRequests || isExporting}
                                loading={loadingRepairRequests || isExporting}
                            />
                        )}
                        {canAdd && (
                            <AddAction
                                onClick={() => {
                                    if (exportInProgress.current) return
                                    navigate('/repair/requests/create', {
                                        state: {
                                            from: location.pathname,
                                        },
                                    })
                                }}
                                disabled={loadingRepairRequests || isExporting}
                                loading={loadingRepairRequests}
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
                        aria-controls="repair-filters"
                        disabled={isExporting}
                        onClick={() => {
                            if (exportInProgress.current) return
                            setFiltersOpen((prev) => !prev)
                        }}
                    />
                }
                trailing={
                    <ResetAction
                        onClick={handleResetFilters}
                        disabled={loadingRepairRequests || deleteRepairRequest.isPending || isExporting}
                        loading={loadingRepairRequests}
                    />
                }
                items={[
                    {
                        key: 'executor',
                        label: 'Исполнитель',
                        value: executorName,
                    },
                    {
                        key: 'customer',
                        label: 'Контрагент',
                        value: customerInputValue,
                    },
                    {
                        key: 'object',
                        label: 'Объект',
                        value: objectInputValue,
                    },
                    {
                        key: 'status',
                        label: 'Статус',
                        value: statusInputValue,
                    },
                    {
                        key: 'location',
                        label: 'Место',
                        value: locationInputValue,
                    },
                    {
                        key: 'logistics',
                        label: 'Операция',
                        value: logisticsInputValue,
                    },
                ]}
            />

            <Collapse
                component="form"
                id="repair-filters"
                onSubmit={handleApplyFilters}
                in={filtersOpen}
                sx={{ pointerEvents: isExporting ? 'none' : 'auto', opacity: isExporting ? 0.6 : 1 }}
            >
                <AppSelectField
                    id="repair-company"
                    label="Ремонтирующая компания"
                    value={draftFilters.repairCompanyId}
                    options={repairCompanies}
                    onChange={handleRepairCompanyChange}
                    disabled={isExporting}
                    searchable
                    fullWidth
                    sx={{ maxWidth: 420, mt: 1 }}
                />

                <Box sx={sx.filters}>
                    <DateRangeFields
                        filters={draftFilters}
                        onChange={handleFilterChange}
                        onDateBlur={handleFilterDateBlur}
                        disabled={isExporting}
                        fromId="repair-date-from"
                        toId="repair-date-to"
                    />

                    <Box sx={sx.filterColumn}>
                        <AppSelectField
                            id="repair-customer"
                            label="Контрагент"
                            value={draftFilters.customerId}
                            options={customers}
                            onChange={handleCustomerChange}
                            disabled={isExporting}
                            searchable
                            fullWidth
                        />

                        <AppSelectField
                            id="repair-object"
                            label="Объект"
                            value={draftFilters.objectId}
                            options={customerObjects}
                            onChange={(value) => handleFilterChange('objectId', value)}
                            disabled={!draftFilters.customerId || isExporting}
                            searchable
                            fullWidth
                        />
                    </Box>

                    <Box sx={sx.filterColumn}>
                        <AppSelectField
                            id="repair-status"
                            label="Статус"
                            value={draftFilters.status}
                            options={toSelectOptions(statusOptions)}
                            onChange={(value) => handleFilterChange('status', value)}
                            disabled={isExporting}
                            fullWidth
                        />

                        <AppSelectField
                            id="repair-location"
                            label="Место"
                            value={draftFilters.location}
                            options={toSelectOptions(locationOptions)}
                            onChange={(value) => handleFilterChange('location', value)}
                            disabled={isExporting}
                            fullWidth
                        />

                        <AppSelectField
                            id="repair-logistics"
                            label="Операция"
                            value={draftFilters.logisticsType}
                            options={toSelectOptions(repairLogisticsFilterOptions)}
                            onChange={(value) => handleFilterChange('logisticsType', value)}
                            disabled={isExporting}
                            fullWidth
                        />
                    </Box>
                </Box>

                <Box sx={sx.actions}>
                    <ApplyAction
                        onClick={(event) => event.currentTarget.form.requestSubmit()}
                        sx={sx.applyButton}
                        disabled={loadingRepairRequests || deleteRepairRequest.isPending || isExporting}
                        loading={loadingRepairRequests || deleteRepairRequest.isPending}
                    />
                </Box>
            </Collapse>

            <Divider sx={sx.tableDivider} />

            {requestsError && !(page > 1 && isRepairRequestsPageOutOfRange(requestsError)) && (
                <ErrorState
                    error={requestsError}
                    onRetry={() => {
                        if (exportInProgress.current) return
                        refetchRequests()
                    }}
                    loading={loadingRepairRequests || isExporting}
                />
            )}

            <TableContainer>
                <Table size="small">
                    <TableHead>
                        <TableRow>
                            <TableCell sx={headerCellSx}>№</TableCell>
                            <TableCell sx={dateHeaderSx}>Открыта</TableCell>
                            <TableCell sx={dateHeaderSx}>Закрыта</TableCell>
                            <TableCell sx={headerCellSx}>Контрагент</TableCell>
                            <TableCell sx={headerCellSx}>Объект</TableCell>
                            <TableCell sx={headerCellSx}>Исполнитель</TableCell>
                            <TableCell sx={headerCellSx}>Статус</TableCell>
                            <TableCell sx={headerCellSx}>Вид заявки</TableCell>
                            <TableCell sx={headerCellSx}>Сумма</TableCell>
                            <TableCell sx={headerCellSx}>Перевыставлено</TableCell>
                            <TableCell sx={headerCellSx}>Действия</TableCell>
                        </TableRow>
                    </TableHead>

                    <TableBody>
                        {rows.map((request) => (
                            <DescriptionTableRow
                                key={request.id}
                                description={request.description}
                                objectTooltip={request.construction_object?.address ?? 'Адрес не указан'}
                                amountTooltip={(
                                    <>
                                        <div>Запчасти: {formatExpense(request.parts_sum)}</div>
                                        <div>Услуги: {formatExpense(request.services_sum)}</div>
                                    </>
                                )}
                                tooltipsEnabled={tooltipsEnabled}
                                hover={!isExporting}
                                onClick={() => {
                                    if (exportInProgress.current) return
                                    navigate(`/repair/requests/${request.id}`)
                                }}
                                sx={{ cursor: isExporting ? 'default' : 'pointer' }}
                            >
                                <TableCell>{request.id}</TableCell>

                                <TableCell>{formatDateYear(request.request_date)}</TableCell>
                                <TableCell>{formatDateYear(request.closing_date)}</TableCell>

                                <TableCell>{request.construction_object?.customer_name ?? '—'}</TableCell>

                                <TableCell data-row-tooltip-object>
                                    {request.construction_object?.name ?? '—'}
                                </TableCell>

                                <TableCell sx={{ minWidth: 140, maxWidth: 280, overflowWrap: 'anywhere' }}>
                                    {request.repair_company_name || '—'}
                                </TableCell>

                                <TableCell sx={statusCellSx[request.status]}>
                                    {statusOptions[request.status] ?? request.status}
                                </TableCell>

                                <TableCell>{getRepairScenarioLabel(request)}</TableCell>

                                <TableCell data-row-tooltip-amount sx={amountCellSx}>
                                    {formatRubles(request.request_sum)}
                                </TableCell>

                                <TableCell sx={amountCellSx}>
                                    {formatRubles(request.rebillable_sum)}
                                </TableCell>

                                <TableCell data-row-tooltip-excluded onClick={(event) => event.stopPropagation()}>
                                    <Box
                                        sx={{
                                            display: 'flex',
                                            gap: 1,
                                        }}
                                    >
                                        {canPrint && (
                                            <PrintAction
                                                title="Печать соглашения"
                                                aria-label="Печать соглашения"
                                                disabled={
                                                    isExporting || !isRepairAgreementEligible(request) || loadingAgreementId !== null
                                                }
                                                loading={loadingAgreementId === request.id}
                                                onClick={(event) => handlePrintClaim(event, request)}
                                            />
                                        )}

                                        {canDelete && (
                                            <DeleteAction
                                                disabled={isExporting}
                                                loading={deleteRepairRequest.isPending && deleteTarget?.id === request.id}
                                                onClick={(event) => handleDeleteClick(event, request)}
                                            />
                                        )}

                                        {request.closing_files?.length > 0 && (
                                            <RepairClosingFilesMenu
                                                files={request.closing_files}
                                                onView={(file) => viewClosingFile(request.id, file, showSnackbar)}
                                                disabled={isExporting}
                                            />
                                        )}
                                    </Box>
                                </TableCell>
                            </DescriptionTableRow>
                        ))}
                    </TableBody>
                </Table>
            </TableContainer>

            <Box
                sx={{
                    display: 'flex',
                    justifyContent: 'center',
                    mt: 2,
                }}
            >
                <Pagination
                    page={page}
                    count={pageCount}
                    onChange={(_, value) => {
                        if (exportInProgress.current) return
                        setPage(value)
                    }}
                    disabled={loadingRepairRequests || deleteRepairRequest.isPending || isExporting}
                />
            </Box>

            {canPrint && agreementRequest && (
                <RepairAgreementPrintDialog
                    key={agreementRequest.id}
                    request={agreementRequest}
                    onClose={() => setAgreementRequest(null)}
                    onPrinted={() => {
                        setAgreementRequest(null)
                        showSnackbar('Соглашение сформировано.')
                    }}
                />
            )}

            <ConfirmDialog
                open={Boolean(deleteTarget)}
                title="Удалить заявку?"
                text={deleteTarget ? `Заявка №${deleteTarget.id} будет удалена без возможности восстановления.` : ''}
                confirmText="Удалить"
                cancelText="Отмена"
                onClose={handleCancelDelete}
                onConfirm={handleConfirmDelete}
                loading={deleteRepairRequest.isPending || isExporting}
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
