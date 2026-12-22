import React, { useEffect } from 'react'

import {
    Alert,
    Autocomplete,
    Button,
    Dialog,
    DialogContent,
    DialogTitle,
    Divider,
    Stack,
    TextField,
    Typography,
    useMediaQuery,
} from '@mui/material'
import { useTheme } from '@mui/material/styles'

import FormActions from '../../components/ui/FormActions.jsx'
import DeleteAction from '../../components/ui/buttons/DeleteAction.jsx'
import ConfirmDialog from '../../components/ui/feedback/ConfirmDialog.jsx'
import useConfirm from '../../hooks/useConfirm.js'
import { useFormLogic } from '../../hooks/useEntityForm.js'

import { priceDialogSx as sx } from './PriceDialog.styles.js'
import { usePriceObjects } from './utils/priceObjects.js'

const getToday = () => {
    const now = new Date()

    const year = now.getFullYear()
    const month = String(now.getMonth() + 1).padStart(2, '0')
    const day = String(now.getDate()).padStart(2, '0')

    return `${year}-${month}-${day}`
}

export default function PriceDialog({
    open,
    selection,
    product,
    customers,
    canSave,
    canDelete,
    price = null,
    createMutation,
    updateMutation,
    deleteMutation,
    onClose,
    onSuccess,
    onDeleted,
    onError,
}) {
    const theme = useTheme()
    const fullScreen = useMediaQuery(theme.breakpoints.down('sm'))

    const { confirm, askConfirm, closeConfirm, handleConfirm } = useConfirm()

    const isEdit = Boolean(price)
    const isSale = selection?.type === 'sale'
    const choosingObject = isSale && !isEdit

    const {
        form,
        setForm,
        error: formError,
        setError,
        onChange,
        onSubmit,
    } = useFormLogic({
        isEdit,
        id: price?.id,

        emptyForm: {
            date: getToday(),
            value: '',
        },

        createMutation,
        updateMutation,

        validate: () => canSave && (!choosingObject || Boolean(customer && object)),
        toPayload: (form) => ({
            date: form.date,
            ...(isSale ? { sale_price: form.value } : { purchase_price: form.value }),
            ...(choosingObject ? { construction_object: object.id } : {}),
            ...(!isEdit && !isSale ? { warehouse: selection.entity.id } : {}),
        }),
        onSuccess,
    })

    const customer = choosingObject ? customers.find((item) => item.id === form.customerId) : null
    const { objects, isLoading, isError } = usePriceObjects(open ? customer?.id : null)
    const object = objects.find((item) => item.id === form.objectId)

    useEffect(() => {
        if (!open) {
            return
        }

        setError('')
        setForm({
            customerId: selection?.customer?.id,
            objectId: isSale ? selection.entity.id : null,
            date: price?.date ?? getToday(),
            value: price ? (isSale ? price.sale_price : price.purchase_price) : '',
        })
    }, [open, price, isSale, selection, setForm, setError])

    if (!selection) {
        return null
    }

    const saving = createMutation.isPending || updateMutation.isPending
    const deleting = deleteMutation.isPending
    const busy = saving || deleting

    const handleDelete = () => {
        if (!canDelete || !price?.id) {
            return
        }

        askConfirm({
            title: 'Удалить цену?',
            text: 'Вы действительно хотите удалить эту запись из истории цен?',
            confirmText: 'Удалить',
            cancelText: 'Отмена',
            confirmColor: 'error',

            onConfirm: async () => {
                try {
                    await deleteMutation.mutateAsync(
                        isSale ? { id: price.id, objectId: price.construction_object.id } : price.id,
                    )

                    onDeleted()
                } catch {
                    onError?.('Не удалось удалить цену')
                }
            },
        })
    }

    return (
        <>
            <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="xs" fullScreen={fullScreen}>
                <form onSubmit={onSubmit}>
                    <DialogTitle sx={sx.title}>
                        {!canSave ? 'Цена продажи' : isEdit ? 'Изменить цену' : 'Добавить цену'}
                    </DialogTitle>

                    <Divider sx={sx.divider} />

                    <DialogContent sx={sx.content}>
                        <Stack sx={sx.stack}>
                            {formError && <Alert severity="error">{formError}</Alert>}
                            <Stack spacing={1.5}>
                                <Stack spacing={0.5}>
                                    <Typography variant="caption" color="text.secondary">
                                        Материал
                                    </Typography>

                                    <Typography sx={sx.entityName}>{product?.name ?? '—'}</Typography>
                                </Stack>

                                {choosingObject ? (
                                    <>
                                        <Autocomplete
                                            options={customers}
                                            getOptionKey={(item) => item.id}
                                            getOptionLabel={(item) => item.name}
                                            value={customer ?? null}
                                            disabled={busy}
                                            onChange={(_, next) => {
                                                setError('')
                                                setForm((prev) => ({ ...prev, customerId: next?.id, objectId: null }))
                                            }}
                                            noOptionsText="Покупатели не найдены"
                                            renderInput={(params) => (
                                                <TextField {...params} label="Покупатель" required />
                                            )}
                                        />
                                        <Autocomplete
                                            options={objects}
                                            getOptionKey={(item) => item.id}
                                            getOptionLabel={(item) => item.name}
                                            value={object ?? null}
                                            disabled={!customer || busy}
                                            loading={isLoading}
                                            loadingText="Загрузка объектов…"
                                            noOptionsText="У покупателя нет объектов"
                                            onChange={(_, next) => {
                                                setError('')
                                                onChange('objectId')(next?.id)
                                            }}
                                            renderInput={(params) => (
                                                <TextField
                                                    {...params}
                                                    label="Строительный объект"
                                                    required
                                                    error={isError}
                                                    helperText={isError && 'Не удалось загрузить объекты'}
                                                />
                                            )}
                                        />
                                    </>
                                ) : (
                                    <>
                                        {isSale && (
                                            <Stack spacing={0.5}>
                                                <Typography variant="caption" color="text.secondary">
                                                    Покупатель
                                                </Typography>
                                                <Typography sx={sx.entityName}>{price.customer.name}</Typography>
                                            </Stack>
                                        )}
                                        <Stack spacing={0.5}>
                                            <Typography variant="caption" color="text.secondary">
                                                {isSale ? 'Строительный объект' : 'Склад'}
                                            </Typography>
                                            <Typography sx={sx.entityName}>
                                                {isSale ? price.construction_object.name : selection.entity.name}
                                            </Typography>
                                        </Stack>
                                    </>
                                )}
                            </Stack>

                            <TextField
                                label="Дата"
                                type="date"
                                disabled={!canSave}
                                value={form.date}
                                onChange={onChange('date')}
                                slotProps={{
                                    inputLabel: {
                                        shrink: true,
                                    },
                                }}
                                fullWidth
                                required
                                sx={sx.field}
                            />

                            <TextField
                                label={isSale ? 'Цена продажи' : 'Закупочная цена'}
                                type="number"
                                disabled={!canSave}
                                value={form.value}
                                onChange={onChange('value')}
                                fullWidth
                                required
                                slotProps={{
                                    htmlInput: {
                                        min: 0,
                                        step: '0.01',
                                    },
                                }}
                                sx={sx.field}
                            />
                        </Stack>
                    </DialogContent>

                    <Stack direction="row" alignItems="center" sx={sx.actions}>
                        {isEdit && canDelete && <DeleteAction onClick={handleDelete} disabled={busy} />}

                        {canSave ? (
                            <FormActions
                                submitDisabled={choosingObject && !object}
                                saving={saving}
                                onCancel={onClose}
                                submitLabel={isEdit ? 'Сохранить' : 'Добавить'}
                                cancelFirst
                                sx={sx.formActions}
                            />
                        ) : (
                            <Button onClick={onClose} disabled={busy}>
                                Закрыть
                            </Button>
                        )}
                    </Stack>
                </form>
            </Dialog>

            <ConfirmDialog
                open={confirm.open}
                title={confirm.title}
                text={confirm.text}
                confirmText={confirm.confirmText}
                cancelText={confirm.cancelText}
                confirmColor={confirm.confirmColor}
                onClose={closeConfirm}
                onConfirm={handleConfirm}
                loading={deleting}
            />
        </>
    )
}
