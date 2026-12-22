import { useMemo, useRef, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'

import {
    Alert,
    Box,
    Button,
    CircularProgress,
    Container,
    Dialog,
    DialogActions,
    DialogContent,
    DialogTitle,
    Divider,
    TextField,
    Typography,
} from '@mui/material'

import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import PageHeaderCreateUpdate from '../../components/PageHeaderCreateUpdate.jsx'
import ErrorState from '../../components/ui/ErrorState.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import ConfirmDialog from '../../components/ui/feedback/ConfirmDialog.jsx'
import { useFormLogic } from '../../hooks/useEntityForm.js'
import useSnackbar from '../../hooks/useSnackbar.js'
import { useFileUpload } from '../../hooks/useUploadFile.js'
import { sidebarPageSx } from '../../layouts/AppSidebar.styles.js'
import { useGetConstructionObjectPrices } from '../customers/utils/customers.queries.js'
import { useGetWarehousePrices } from '../warehouses/utils/stocks.queries.js'

import { getOrderFormContentSx, orderFormSx as sx } from './OrderForm.styles.js'
import OrderCustomerFields from './components/OrderCustomerFields.jsx'
import OrderDetailSideBar from './components/OrderDetailSideBar.jsx'
import OrderMainFields from './components/OrderMainFields.jsx'
import OrderProductsList from './components/OrderProductsList.jsx'
import { useLoadingError } from './hooks/useLoadingError.js'
import { useOrderFormData } from './hooks/useOrderFormData.js'
import { useOrderProducts } from './hooks/useOrderProducts.js'
import { useUnsavedGuard } from './hooks/useUnsavedGuard.js'
import { useViewUpd } from './hooks/useViewUpd.js'
import { DeliveryContext } from './utils/DeliveryContext.js'
import { emptyDeliveryInfo, emptyOrderForm } from './utils/order.form.constants.js'
import { toDeliveryPayload, toOrderPayload } from './utils/order.form.mappers.js'
import { getSalesObjectId, hasValidOrderPrices } from './utils/orderPrices.js'
import { getProductId } from './utils/orderProducts.js'
import {
    useCreateOrder,
    useGetOrder,
    useGetOrderResources,
    useUpdateOrder,
    useUploadUpd,
} from './utils/orders.queries.js'

const EMPTY_PRICES = []
const INVALID_SOURCE = new Error('Не удалось загрузить исходную заявку. Проверьте номер заявки.')

const REFERENCE_PRICE_WARNINGS = {
    price_at_sale: {
        updated: 'Цена продажи обновлена по справочнику объекта.',
        missing: 'Для нового объекта не найдена справочная цена. Укажите цену вручную.',
    },
    price_at_purchase: {
        updated: 'Цена склада обновлена по справочнику.',
        missing: 'Для нового склада не найдена справочная цена. Укажите цену вручную.',
    },
}

const formatTons = (value) => {
    const number = Number(value)
    return Number.isFinite(number)
        ? `${number.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} т`
        : '—'
}

export default function OrderFormPage({ readOnly = false }) {
    const { id } = useParams()
    const [searchParams] = useSearchParams()
    const copyFrom = id ? null : searchParams.get('copyFrom')

    // A different source (or switching to ordinary creation) starts a new form.
    const key = id ? `edit:${id}` : copyFrom === null ? 'create' : `copy:${copyFrom}`
    return <OrderForm key={key} id={id} copyFrom={copyFrom} readOnly={readOnly} />
}

function OrderForm({ id, copyFrom, readOnly }) {
    const isEdit = Boolean(id)
    const isCopy = copyFrom !== null
    const copyId = /^[1-9]\d*$/.test(copyFrom) && Number.isSafeInteger(Number(copyFrom)) ? copyFrom : undefined
    const detailId = id ?? copyId

    const [open, setOpen] = useState(false)
    const [orderDelivery, setOrderDelivery] = useState(emptyDeliveryInfo)
    const [passportConflict, setPassportConflict] = useState(null)
    const formRef = useRef(null)
    const submittingRef = useRef(false)
    const confirmedPassportIdsRef = useRef([])

    const { snack, showSnackbar, closeSnackbar } = useSnackbar()

    const handleReferencePricesChange = ({ field, missing }) => {
        if (!isEdit || readOnly) return
        showSnackbar(REFERENCE_PRICE_WARNINGS[field][missing ? 'missing' : 'updated'], 'warning')
    }

    // Verify current access and selectable references before using cached data.
    const refreshOnCopy = isCopy ? { refetchOnMount: 'always' } : {}
    const {
        data: orderResources,
        isPending: loadingResources,
        isFetchedAfterMount: resourcesRefreshed,
        error: loadResourceError,
        refetch,
    } = useGetOrderResources(refreshOnCopy)

    const {
        data: order,
        isPending: loadingOrder,
        isFetchedAfterMount: orderRefreshed,
        error: loadOrderError,
        refetch: refetchOrder,
    } = useGetOrder(detailId, { enabled: Boolean(detailId), ...refreshOnCopy })

    const awaitingSource = isCopy && (resourcesRefreshed === false || orderRefreshed === false)
    const loadingDetails = Boolean(detailId) && loadingOrder
    const isLoadingPage = loadingResources || !orderResources || awaitingSource || loadingDetails || (isEdit && !order)
    const validSource = String(order?.id) === copyId && Array.isArray(order?.order_products)
    const invalidSource = isCopy && (!copyId || (!isLoadingPage && !validSource))
    const pageLoadError = loadResourceError || loadOrderError || (invalidSource ? INVALID_SOURCE : null)

    const retryLoad = () => {
        void refetch()
        if (detailId) void refetchOrder()
    }

    const showPassportSaveConflict = (error) => {
        const response = error?.response?.data
        const conflict = response?.errors ?? response?.detail ?? response
        const code = conflict?.code ?? conflict?.detail?.code

        if (code === 'passport_limit_exceeded') {
            const passports = conflict?.passports ?? conflict?.detail?.passports ?? []
            if (Array.isArray(passports) && passports.length) {
                setPassportConflict(passports)
                return
            }
            showSnackbar('Количество паспорта превышено. Проверьте данные и повторите сохранение.', 'warning')
            return
        }

        if (code === 'passport_number_conflict') {
            showSnackbar('Предложенный номер паспорта уже занят. Откройте подготовленный паспорт и выберите другой номер.', 'warning')
            return
        }

        if (code === 'passport_changed') {
            showSnackbar('Действующий паспорт изменился. Проверьте данные паспорта и повторите сохранение.', 'warning')
            return
        }

        showSnackbar(
            'Не удалось сохранить заявку из-за конфликта данных. Обновите информацию и повторите сохранение.',
            'warning',
        )
    }

    const handleKeepOverrun = () => {
        const ids = (passportConflict ?? [])
            .map((passport) => Number(passport.passport_id))
            .filter((passportId) => Number.isInteger(passportId) && passportId > 0)

        if (!ids.length) {
            showSnackbar('Не удалось определить паспорта для подтверждения.', 'error')
            return
        }

        setPassportConflict(null)
        confirmedPassportIdsRef.current = [...new Set(ids)]

        formRef.current?.requestSubmit()
    }

    const createOrder = useCreateOrder({ onPassportConflict: showPassportSaveConflict })
    const updateOrder = useUpdateOrder({ onPassportConflict: showPassportSaveConflict })
    const uploadUpd = useUploadUpd()

    const handleUploadUpd = useFileUpload(uploadUpd, showSnackbar, {
        successMessage: 'УПД успешно загружен.',
        deleteSuccessMessage: 'УПД успешно удалён.',
        errorMessage: 'Не удалось изменить УПД.',
    })

    const handleViewUpd = useViewUpd(showSnackbar)

    const saving = createOrder.isPending || updateOrder.isPending || uploadUpd.isPending

    const {
        orderProducts,
        setOrderProducts,
        productErrors,
        passportNumberErrors,
        totalWeight,
        normalizeOrderProducts,
        buildProductsPayload,
        validate: validateProducts,
        handleAdd: handleAddProductRow,
        handleChange: handleProductChange,
        handleRemove: handleRemoveProductRow,
    } = useOrderProducts(orderResources?.products)

    const markCleanRef = useRef(null)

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
        emptyForm: emptyOrderForm,
        updateMutation: updateOrder,
        createMutation: createOrder,
        redirectPath: '/',
        toPayload: (currentForm) => {
            const confirmedIds = confirmedPassportIdsRef.current
            confirmedPassportIdsRef.current = []

            const deliveryPayload = toDeliveryPayload(
                orderDelivery,
                isEdit ? (order?.order_delivery ?? order?.delivery ?? null) : null,
            )

            return {
                ...toOrderPayload(currentForm, isEdit ? order : null),
                ...(confirmedIds.length ? { confirmed_passport_ids: confirmedIds } : {}),
                products: buildProductsPayload(orderProducts),
                ...(deliveryPayload !== undefined ? { delivery: deliveryPayload } : {}),
            }
        },
        validate: validateProducts,
        onSuccess: () => markCleanRef.current?.(),
    })

    const productIds = useMemo(() => orderProducts.map(getProductId).filter(Boolean), [orderProducts])

    const constructionObjectId = getSalesObjectId(form)
    const [pendingSelection, setPendingSelection] = useState(null)

    const warehouseId = form.warehouse?.id ?? null

    const {
        data: objectPrices = EMPTY_PRICES,
        isLoading: isLoadingObjectPrices,
        isFetching: isFetchingObjectPrices,
        isSuccess: objectPricesLoaded,
        error: loadObjectPricesError,
    } = useGetConstructionObjectPrices(constructionObjectId, productIds)

    const {
        data: warehousePrices = EMPTY_PRICES,
        isLoading: isLoadingWarehousePrices,
        isFetching: isFetchingWarehousePrices,
        isSuccess: warehousePricesLoaded,
        error: loadWarehousePricesError,
    } = useGetWarehousePrices(warehouseId, productIds)

    // Never serialize an unresolved reference price as 0. Zero itself remains
    // valid when explicitly stored in an order item.
    const invalidItemPrices = orderProducts.some((row) => getProductId(row) && !hasValidOrderPrices(row))
    const pricesNotReady = isFetchingObjectPrices || isFetchingWarehousePrices || invalidItemPrices

    const { isDirty, isInitialized, unavailable, markClean } = useOrderFormData({
        isEdit,
        isCopy,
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
    })

    markCleanRef.current = markClean

    const loadingForm = isLoadingPage || (isCopy && !isInitialized)
    const controlsReadOnly = readOnly || saving || (isCopy && (loadingForm || Boolean(pageLoadError)))
    // Intercept user selections only. Hydration uses the original setter.
    const changeCustomerFields = (update) => {
        if (controlsReadOnly) return
        const next = update(form)
        if (
            isEdit &&
            getSalesObjectId(next) !== constructionObjectId &&
            orderProducts.some((row) => getProductId(row) && row.price_at_sale != null)
        ) {
            setPendingSelection({ update })
            return
        }
        setForm(update)
    }

    const copyErrors = []
    if (isCopy) {
        if (!form.client) copyErrors.push('Выберите поставщика.')
        if (!form.customer) copyErrors.push('Выберите заказчика.')
        if (orderProducts.some((row) => !row.productId && row.quantity)) {
            copyErrors.push('Выберите товар для каждой строки с количеством или удалите строку.')
        }
    }
    const saveDisabled = controlsReadOnly || pricesNotReady || copyErrors.length > 0 || (isEdit && !isDirty)

    const handleSubmit = async (event) => {
        event.preventDefault()
        if (saveDisabled || submittingRef.current) {
            if (pricesNotReady) {
                showSnackbar('Дождитесь загрузки цен или заполните отсутствующие цены.', 'warning')
            }
            return
        }

        // A second submit can arrive before React Query renders its pending state.
        submittingRef.current = true
        try {
            await onSubmit()
        } finally {
            submittingRef.current = false
        }
    }

    const { confirmOpen, handleConfirm, handleCancel } = useUnsavedGuard(!readOnly && isDirty && !saving)

    useLoadingError(setError, {
        loadResourceError,
        loadOrderError,
        loadObjectPricesError,
        loadWarehousePricesError,
    })

    const deliveryContextValue = useMemo(
        () => ({
            data: orderDelivery,
            update: (newData) => setOrderDelivery((prev) => ({ ...prev, ...newData })),
        }),
        [orderDelivery],
    )

    return (
        <DeliveryContext.Provider value={deliveryContextValue}>
            <Box sx={sidebarPageSx.page} inert={saving} aria-busy={saving}>
                <OrderDetailSideBar
                    readOnly={controlsReadOnly}
                    isEdit={isEdit}
                    open={open}
                    setOpen={setOpen}
                    objectPrices={objectPrices}
                    loadingObjectPrices={isLoadingObjectPrices}
                    warehousePrices={warehousePrices}
                    loadingWarehousePrices={isLoadingWarehousePrices}
                    objectPricesReady={!constructionObjectId || (objectPricesLoaded && !isFetchingObjectPrices)}
                    objectPricesError={loadObjectPricesError}
                    warehousePricesReady={!warehouseId || (warehousePricesLoaded && !isFetchingWarehousePrices)}
                    pricesHydrated={(!isEdit && !isCopy) || isInitialized}
                    onReferencePricesChange={handleReferencePricesChange}
                    orderProducts={orderProducts}
                    setOrderProducts={setOrderProducts}
                    orderResources={orderResources}
                    form={form}
                    setForm={setForm}
                />

                <Box sx={getOrderFormContentSx(open)}>
                    <Container maxWidth="lg" sx={sx.container}>
                        <AppBreadcrumbs />

                        <Box component="form" ref={formRef} noValidate onSubmit={handleSubmit} sx={sx.form}>
                            <Box sx={sx.header}>
                                <PageHeaderCreateUpdate
                                    isEdit={isEdit}
                                    orderId={form.id}
                                    saving={saving}
                                    saveDisabled={saveDisabled}
                                    newOrder={copyId ? `Создание заявки на основе заявки №${copyId}` : 'Создание заявки'}
                                    editOrder={readOnly ? 'Просмотр заявки' : 'Редактирование заявки'}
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
                                    onRetry={isCopy && !copyId ? undefined : retryLoad}
                                    loading={loadingResources || loadingDetails}
                                />
                            ) : loadingForm ? (
                                <Box sx={sx.loading}>
                                    <CircularProgress aria-label="Загрузка..." />
                                </Box>
                            ) : (
                                <>
                                    {unavailable?.length > 0 && (
                                        <Alert severity="warning" sx={{ mb: 2 }}>
                                            Не удалось перенести недоступные данные ({unavailable.join(', ')}).
                                            Проверьте поля и выберите замену.
                                        </Alert>
                                    )}
                                    {copyErrors.length > 0 && (
                                        <Alert severity="error" sx={{ mb: 2 }}>
                                            {copyErrors.join(' ')}
                                        </Alert>
                                    )}
                                    <Box sx={sx.mainFields}>
                                        <OrderMainFields
                                            readOnly={controlsReadOnly}
                                            form={form}
                                            setForm={setForm}
                                            onChange={onChange}
                                            orderResources={orderResources}
                                            isEdit={isEdit}
                                            order={isEdit ? order : null}
                                            onDownloadUpd={handleUploadUpd}
                                            onViewUpd={handleViewUpd}
                                        />

                                        {/* Reset MUI's internal search text if a pending selection is cancelled. */}
                                        <OrderCustomerFields
                                            key={pendingSelection ? 'confirming' : 'active'}
                                            readOnly={controlsReadOnly}
                                            form={form}
                                            setForm={changeCustomerFields}
                                            orderResources={orderResources}
                                            refetchOrderResources={refetch}
                                        />
                                    </Box>

                                    <TextField
                                        disabled={controlsReadOnly}
                                        size="small"
                                        label="Примечание"
                                        value={form.description || ''}
                                        onChange={onChange('description')}
                                        multiline
                                        rows={2}
                                        fullWidth
                                        sx={sx.note}
                                    />
                                </>
                            )}

                            {!pageLoadError && !loadingForm && (
                                <Box sx={sx.products}>
                                    <OrderProductsList
                                        readOnly={controlsReadOnly}
                                        rows={orderProducts}
                                        productErrors={productErrors}
                                        passportNumberErrors={passportNumberErrors}
                                        productsList={orderResources?.products || []}
                                        packsList={orderResources?.pack_types || []}
                                        orderId={isEdit ? id : null}
                                        targetStatus={form.status}
                                        deliveryDate={form.delivery_date}
                                        onAdd={handleAddProductRow}
                                        onChange={handleProductChange}
                                        onRemove={handleRemoveProductRow}
                                    />
                                </Box>
                            )}
                        </Box>

                        <Divider sx={sx.bottomDivider} />

                        <Box sx={sx.weight}>
                            <Typography variant="body1" color="text.secondary" sx={sx.weightLabel}>
                                Вес:
                            </Typography>

                            <Typography variant="body1" color="text.secondary">
                                {totalWeight.toFixed(2)} т
                            </Typography>
                        </Box>

                        {pendingSelection && (
                            <ConfirmDialog
                                open
                                title="Заменить цены продажи?"
                                text="При смене объекта текущие цены продажи, включая введённые вручную, будут сброшены. Если для нового объекта нет цены, её нужно будет указать вручную."
                                confirmText="Заменить цены"
                                cancelText="Отмена"
                                onClose={() => setPendingSelection(null)}
                                onConfirm={() => {
                                    if (!controlsReadOnly) setForm(pendingSelection.update)
                                    setPendingSelection(null)
                                }}
                            />
                        )}

                        <ConfirmDialog
                            open={confirmOpen}
                            title="Есть несохранённые изменения"
                            text="Вы изменили форму. Уйти без сохранения?"
                            confirmText="Уйти"
                            cancelText="Остаться"
                            onClose={handleCancel}
                            onConfirm={handleConfirm}
                        />

                        <Dialog
                            open={Boolean(passportConflict)}
                            onClose={() => setPassportConflict(null)}
                            maxWidth="sm"
                            fullWidth
                        >
                            <DialogTitle sx={{ pb: 2, fontSize: '1.2rem', fontWeight: 600 }}>
                                Превышение количества по паспортам:
                            </DialogTitle>
                            <DialogContent sx={{ pt: '8px !important', pb: '4px !important' }}>
                                <Box component="ul" sx={{ pl: 3.5, my: 0, '& > li:not(:last-child)': { mb: 1.5 } }}>
                                    {(passportConflict ?? []).map((passport) => (
                                        <Box
                                            component="li"
                                            key={`${passport.product_id}-${passport.passport_id}`}
                                            sx={{ pl: 0.5, '&::marker': { color: 'text.secondary' } }}
                                        >
                                            <Box sx={{ display: 'flex', flexWrap: 'wrap', columnGap: 1, rowGap: 0.5 }}>
                                                <Typography variant="body2">
                                                    {passport.product_title} · Паспорт № {passport.passport_number}
                                                </Typography>
                                                <Typography
                                                    variant="body2"
                                                    sx={{ color: 'error.light', opacity: 0.85, fontWeight: 400 }}
                                                >
                                                    · Превышение: {formatTons(passport.exceeded_quantity)}
                                                </Typography>
                                            </Box>
                                        </Box>
                                    ))}
                                </Box>
                                <Typography color="text.secondary" sx={{ mt: 3, fontSize: '0.9rem', lineHeight: 1.45 }}>
                                    Вернуться для создания новых паспортов или сохранить с указанными превышениями?
                                </Typography>
                            </DialogContent>
                            <DialogActions sx={{ px: 3, pt: 0, pb: 2, gap: 1 }}>
                                <Button type="button" color="inherit" onClick={() => setPassportConflict(null)}>
                                    Вернуться
                                </Button>
                                <Button type="button" variant="contained" disabled={saving} onClick={handleKeepOverrun}>
                                    Сохранить
                                </Button>
                            </DialogActions>
                        </Dialog>

                        <AppSnackbar
                            open={snack.open}
                            message={snack.message}
                            severity={snack.severity}
                            onClose={closeSnackbar}
                        />
                    </Container>
                </Box>
            </Box>
        </DeliveryContext.Provider>
    )
}
