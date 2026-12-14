import React, { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'

import { Alert, Box, CircularProgress, Divider, Stack, Typography } from '@mui/material'

import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import PageHeaderCreateUpdate from '../../components/PageHeaderCreateUpdate.jsx'
import ErrorState from '../../components/ui/ErrorState.jsx'
import AddAction from '../../components/ui/buttons/AddAction.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import ConfirmDialog from '../../components/ui/feedback/ConfirmDialog.jsx'
import { useFormLogic } from '../../hooks/useEntityForm.js'
import useSnackbar from '../../hooks/useSnackbar.js'
import { entityTableListSx as listSx } from '../../styles/entityTableList.styles.js'
import { firstError } from '../../utils/apiError.js'
import {
    useGetCustomerContracts,
    useGetCustomerObjects,
    useGetCustomers,
} from '../customers/utils/customers.queries.js'
import { useLoadingError } from '../orders/hooks/useLoadingError.js'
import { useUnsavedGuard } from '../orders/hooks/useUnsavedGuard.js'

import { repairRequestFormSx as sx } from './RepairRequestForm.styles.js'
import RepairRequestDescription from './components/RepairRequestDescription.jsx'
import RepairRequestExecutionFields from './components/RepairRequestExecutionFields.jsx'
import RepairRequestMainFields from './components/RepairRequestMainFields.jsx'
import RepairSpecificationPartsList from './components/RepairSpecificationPartsList.jsx'
import RepairSpecificationServicesList from './components/RepairSpecificationServicesList.jsx'
import { useRepairRequestFormData } from './hooks/useRepairRequestFormData.js'
import { useRepairSpecifications } from './hooks/useRepairSpecifications.js'
import {
    useDeleteClosingFile,
    useDeleteRequestFile,
    useGetRepairFiles,
    useUploadClosingFile,
    useUploadRequestFile,
} from './utils/repair.files.queries.js'
import {
    clearRebillableOnRegulatorySwitch,
    getRepairRelationId,
    isLegacyLinkedWorkshop,
    isRegulatoryRepair,
    toRepairRequestPayload,
} from './utils/repair.form.mappers.js'
import { useGetSpareParts } from './utils/repair.parts.queries.js'
import {
    useCreateRepairRequest,
    useGetRepairCompanies,
    useGetRepairRequest,
    useUpdateRepairRequest,
} from './utils/repair.queries.js'
import { useGetRepairServices } from './utils/repair.services.queries.js'
import { createEmptyRequestForm } from './utils/request.form.constants.js'
import { transitionRepairContextWithDraft } from './utils/repairContextDraft.js'
import { viewClosingFile } from './utils/viewClosingFile.js'

const formatPrice = (value) => {
    const [whole, cents] = value.split('.')
    return `${BigInt(whole).toLocaleString('ru-RU')},${cents}`
}

export default function RepairRequestFormPage() {
    const { id } = useParams()
    const isEdit = Boolean(id)
    const { snack, showSnackbar, closeSnackbar } = useSnackbar()

    const {
        data: repairRequest,
        isPending: loadingRequest,
        error: loadRequestError,
        refetch: refetchRequest,
    } = useGetRepairRequest(id, { enabled: isEdit })

    const { data: customers = [] } = useGetCustomers()
    const { data: spareParts = [] } = useGetSpareParts()
    const { data: repairServices = [] } = useGetRepairServices()

    const createRepairRequest = useCreateRepairRequest()
    const updateRepairRequest = useUpdateRepairRequest()
    const { data: repairCompanies = [] } = useGetRepairCompanies()
    const { data: repairFiles, isLoading: loadingFiles } = useGetRepairFiles(id)

    const uploadRequestFile = useUploadRequestFile()
    const deleteRequestFile = useDeleteRequestFile()

    const uploadClosingFile = useUploadClosingFile()
    const deleteClosingFile = useDeleteClosingFile()

    const saving = createRepairRequest.isPending || updateRepairRequest.isPending
    const filePending = uploadRequestFile.isPending || deleteRequestFile.isPending ||
        uploadClosingFile.isPending || deleteClosingFile.isPending
    const formBusy = saving || filePending
    const fileMutationInFlight = useRef(false)

    const filesData = Array.isArray(repairFiles) ? repairFiles[0] : repairFiles

    const requestFiles = filesData?.request_files ?? []
    const closingFiles = filesData?.closing_files ?? []

    const mutateFile = async (mutation, variables, successMessage, errorMessage) => {
        // A second event can arrive before TanStack Query's pending state renders.
        if (!id || formBusy || fileMutationInFlight.current) return false
        fileMutationInFlight.current = true
        try {
            await mutation.mutateAsync({ requestId: id, ...variables })
            showSnackbar(successMessage, 'success')
            return true
        } catch (error) {
            showSnackbar(firstError(error) || errorMessage, 'error')
            return false
        } finally {
            fileMutationInFlight.current = false
        }
    }

    const isLoadingPage = isEdit && (loadingRequest || loadingFiles || !repairRequest)
    const pageLoadError = loadRequestError

    const {
        specifications,
        setSpecifications,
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
        validate: validateSpecifications,
        handleAddService,
        handleAddPart,
        handleChange: updateSpecification,
        handleRemove: handleSpecificationRemove,
    } = useRepairSpecifications()

    const markCleanRef = useRef(null)
    const [showObjectError, setShowObjectError] = useState(false)

    // Kept only in memory while the form is open; never included in the payload.
    const rentalContextDraftRef = useRef(null)
    useEffect(() => {
        // Navigating to another request must not restore the previous request's relations.
        rentalContextDraftRef.current = null
    }, [id, isEdit])

    const {
        form,
        setForm,
        error: formError,
        setError,
        onChange,
        onSubmit,
    } = useFormLogic({
        isEdit,
        id,
        emptyForm: createEmptyRequestForm,
        updateMutation: updateRepairRequest,
        createMutation: createRepairRequest,
        redirectPath: '/repair/requests',

        toPayload: (form) =>
            toRepairRequestPayload(
                form,
                !isEdit || specificationsChanged ? buildSpecificationsPayload(specifications, isEdit) : undefined,
                isEdit ? repairRequest : null,
            ),

        // Validate the specification only when it will be submitted.
        validate: () => (isEdit && !specificationsChanged) || validateSpecifications(),
        onSuccess: () => {
            rentalContextDraftRef.current = null
            markCleanRef.current?.()
        },
    })

    const { isDirty, specificationsChanged, markClean } = useRepairRequestFormData({
        isEdit,
        repairRequest,
        isLoadingPage,
        pageLoadError,
        form,
        specifications,
        setForm,
        setSpecifications,
        normalizeSpecifications,
    })

    markCleanRef.current = markClean

    const { confirmOpen, handleConfirm, handleCancel } = useUnsavedGuard(isDirty && !saving)

    const { data: customerObjects = [] } = useGetCustomerObjects(form.customerId)
    const {
        data: customerContracts = [],
        isLoading: contractsLoading,
        isError: contractsError,
    } = useGetCustomerContracts(form.customerId)
    const selectedContractId = getRepairRelationId(form.rental_contract) ?? ''
    const isLegacyWorkshop = isLegacyLinkedWorkshop(isEdit ? repairRequest : null)
    const showRentalContext =
        form.location === 'site' ||
        Boolean(form.is_after_return) ||
        (isLegacyWorkshop &&
            form.location === 'workshop' &&
            (Boolean(form.customerId) || getRepairRelationId(form.construction_object) || selectedContractId))
    const isRegulatory = isRegulatoryRepair(form) && !showRentalContext
    const originalHadRentalContext = Boolean(
        getRepairRelationId(repairRequest?.construction_object) || getRepairRelationId(repairRequest?.rental_contract),
    )
    const contextWillBeCleared = isEdit && isRegulatory && originalHadRentalContext
    const isLogistics = form.location === 'site' && form.logistics_type != null
    const requiresObject = form.location === 'site' || Boolean(form.is_after_return)
    const missingObject = requiresObject && !getRepairRelationId(form.construction_object)

    const handleSpecificationChange = (rowId, updates) => {
        if (formBusy || fileMutationInFlight.current) return
        // Defensive guard: a regulatory repair cannot mark a line for rebilling.
        const safeUpdates = isRegulatory && updates?.is_rebillable === true
            ? { ...updates, is_rebillable: false }
            : updates
        updateSpecification(rowId, safeUpdates)
    }

    const handleSelectChange = (field, value) => {
        if (formBusy || fileMutationInFlight.current) return
        if (
            field === 'location' ||
            field === 'is_after_return' ||
            field === 'construction_object'
        ) {
            setShowObjectError(false)
        }
        // Only mode toggles can restore an unsaved rental context. The saved
        // regulatory form itself continues to have empty rental relations.
        const { form: nextForm, draft } = transitionRepairContextWithDraft(
            form,
            field,
            value,
            rentalContextDraftRef.current,
        )
        if (field === 'location' || field === 'is_after_return') {
            rentalContextDraftRef.current = draft
        }
        setSpecifications((items) => clearRebillableOnRegulatorySwitch(items, form, nextForm))
        setForm(nextForm)
    }

    const handleSubmit = (event) => {
        if (formBusy || fileMutationInFlight.current) {
            event.preventDefault()
            return
        }
        if (isRegulatory && specifications.some((item) => item.is_rebillable)) {
            event.preventDefault()
            setError('Для регламентного ремонта отключите перевыставление расходов во всех позициях.')
            return
        }
        if (isLogistics && !getRepairRelationId(form.repair_company)) {
            event.preventDefault()
            setError('Выберите ремонтирующую компанию.')
            return
        }
        if (missingObject) {
            event.preventDefault()
            setShowObjectError(true)
            return
        }
        setShowObjectError(false)
        setError(null)
        onSubmit(event)
    }

    const handleCustomerChange = (value) => {
        if (formBusy || fileMutationInFlight.current) return
        setShowObjectError(false)
        const nextForm = {
            ...form,
            customerId: value,
            construction_object: '',
            rental_contract: '',
        }
        setSpecifications((items) => clearRebillableOnRegulatorySwitch(items, form, nextForm))
        setForm((prev) => ({
            ...prev,
            customerId: value,
            construction_object: '',
            rental_contract: '',
        }))
    }

    useLoadingError(setError, {
        loadRequestError,
    })

    return (
        <Box sx={listSx.page}>
            <AppBreadcrumbs />

            <Box component="form" noValidate onSubmit={handleSubmit} aria-busy={formBusy} sx={sx.form}>
                <Box sx={sx.header}>
                    <PageHeaderCreateUpdate
                        isEdit={isEdit}
                        orderId={id}
                        saving={saving}
                        saveDisabled={formBusy || (isEdit && !isDirty)}
                        cancelDisabled={formBusy}
                        newOrder="Заявка на ремонт"
                        editOrder="Редактирование заявки на ремонт"
                    />
                </Box>

                <Divider sx={sx.divider} />

                {formError && !pageLoadError && (
                    <Alert severity="error" sx={{ mb: 2 }}>
                        {formError}
                    </Alert>
                )}

                {pageLoadError ? (
                    <ErrorState
                        error={pageLoadError}
                        onRetry={() => {
                            if (isEdit) {
                                void refetchRequest()
                            }
                        }}
                        loading={loadingRequest}
                    />
                ) : isLoadingPage ? (
                    <Box sx={sx.loading}>
                        <CircularProgress aria-label="Загрузка..." />
                    </Box>
                ) : (
                    <>
                        <Box sx={sx.formColumns}>
                            <RepairRequestMainFields
                                form={form}
                                originalRequest={isEdit ? repairRequest : null}
                                customers={customers}
                                customerObjects={customerObjects}
                                repairCompanies={repairCompanies}
                                customerContracts={customerContracts}
                                contractsLoading={contractsLoading}
                                contractsError={contractsError}
                                selectedContractId={selectedContractId}
                                showObjectError={showObjectError && missingObject}
                                showRentalContext={showRentalContext}
                                isRegulatory={isRegulatory}
                                contextWillBeCleared={contextWillBeCleared}
                                onChange={onChange}
                                onSelectChange={handleSelectChange}
                                onCustomerChange={handleCustomerChange}
                                requestId={id}
                                requestFiles={requestFiles}
                                onUploadFile={(variables) => mutateFile(
                                    uploadRequestFile, variables, 'Файл успешно загружен', 'Не удалось загрузить файл',
                                )}
                                onDeleteFile={(fileId) => mutateFile(
                                    deleteRequestFile, { fileId }, 'Файл удалён', 'Не удалось удалить файл',
                                )}
                                uploadingFile={uploadRequestFile.isPending}
                                deletingFileId={deleteRequestFile.isPending ? deleteRequestFile.variables?.fileId : null}
                                disabled={formBusy}
                            />

                            <RepairRequestExecutionFields
                                form={form}
                                onAfterReturnChange={(value) => handleSelectChange('is_after_return', value)}
                                onChange={onChange}
                                onSelectChange={handleSelectChange}
                                requestId={id}
                                closingFiles={closingFiles}
                                onUploadFile={(variables) => mutateFile(
                                    uploadClosingFile, variables, 'Файл успешно загружен', 'Не удалось загрузить файл',
                                )}
                                onDeleteFile={(fileId) => mutateFile(
                                    deleteClosingFile,
                                    { fileId },
                                    'Закрывающий файл удалён.',
                                    'Не удалось удалить закрывающий файл.',
                                )}
                                onViewFile={(file) => viewClosingFile(id, file, showSnackbar)}
                                uploadingFile={uploadClosingFile.isPending}
                                deletingFileId={deleteClosingFile.isPending ? deleteClosingFile.variables?.fileId : null}
                                disabled={formBusy}
                            />

                            <RepairRequestDescription form={form} onChange={onChange} disabled={formBusy} />
                        </Box>
                    </>
                )}
            </Box>

            <Divider sx={sx.divider} />

            {isRegulatory && (
                <Typography variant="caption" color="text.secondary" sx={{ px: 1, mb: 1 }}>
                    Регламентный ремонт: расходы не перевыставляются заказчику.
                </Typography>
            )}

            <Box sx={sx.specificationSection}>
                <Stack sx={sx.specificationHeader} direction="row">
                    <Typography variant="h6" sx={sx.specificationGrandTotalValue}>
                        УСЛУГИ
                    </Typography>
                    <AddAction onClick={handleAddService} disabled={formBusy} />
                </Stack>

                <Divider sx={sx.divider} />

                <RepairSpecificationServicesList
                    disabled={formBusy}
                    disableRebillable={isRegulatory}
                    rows={serviceSpecifications}
                    serviceErrors={specificationErrors}
                    servicesList={repairServices}
                    onChange={handleSpecificationChange}
                    onRemove={handleSpecificationRemove}
                    totalServicesPrice={formatPrice(totalServicesPrice)}
                    totalServicesPriceRebillable={formatPrice(totalServicesPriceRebillable)}
                />
            </Box>

            <Box sx={sx.specificationSection}>
                <Stack sx={sx.specificationHeader} direction="row">
                    <Typography variant="h6" sx={sx.specificationGrandTotalValue}>
                        ЗАПЧАСТИ
                    </Typography>

                    <AddAction onClick={handleAddPart} disabled={formBusy} />
                </Stack>

                <Divider sx={sx.divider} />

                <RepairSpecificationPartsList
                    disabled={formBusy}
                    disableRebillable={isRegulatory}
                    rows={partSpecifications}
                    partErrors={specificationErrors}
                    partsList={spareParts}
                    onChange={handleSpecificationChange}
                    onRemove={handleSpecificationRemove}
                    totalPartsPrice={formatPrice(totalPartsPrice)}
                    totalPartsPriceRebillable={formatPrice(totalPartsPriceRebillable)}
                />
            </Box>

            <Box sx={sx.specificationGrandTotal}>
                <Typography variant="h6" sx={sx.specificationGrandTotalValue}>
                    Наши расходы: {formatPrice(totalPrice)} руб.
                </Typography>

                <Typography variant="h6">
                    К перевыставлению: {formatPrice(totalRebillablePrice)} руб.
                </Typography>
            </Box>

            <ConfirmDialog
                open={confirmOpen}
                title="Есть несохранённые изменения"
                text="Вы изменили форму. Уйти без сохранения?"
                confirmText="Уйти"
                cancelText="Остаться"
                onClose={handleCancel}
                onConfirm={handleConfirm}
            />

            <AppSnackbar open={snack.open} message={snack.message} severity={snack.severity} onClose={closeSnackbar} />
        </Box>
    )
}
