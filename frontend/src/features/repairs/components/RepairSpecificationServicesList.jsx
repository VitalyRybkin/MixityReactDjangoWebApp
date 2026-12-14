import { useMemo, useState } from 'react'

import { Autocomplete, Box, Checkbox, Divider, FormControlLabel, Stack, TextField, Typography } from '@mui/material'

import PriceField from '../../../components/ui/PriceField.jsx'
import AddAction from '../../../components/ui/buttons/AddAction.jsx'
import DeleteAction from '../../../components/ui/buttons/DeleteAction.jsx'
import ReferenceItemCreateDialog from '../../../components/ui/dialogs/ReferenceItemCreateDialog.jsx'
import { withCurrentRepairOption } from '../utils/repair.form.mappers.js'
import { useCreateRepairService } from '../utils/repair.services.queries.js'

import RepairRebillAmountField from './RepairRebillAmountField.jsx'
import { repairSpecificationListSx as sx } from './RepairSpecificationList.styles.js'

export default function RepairSpecificationServicesList({
    rows,
    disabled,
    disableRebillable = false,
    serviceErrors = {},
    servicesList,
    onChange,
    onRemove,
    totalServicesPrice,
    totalServicesPriceRebillable,
}) {
    const selectedServiceIds = useMemo(() => rows.map((row) => row.serviceId).filter(Boolean), [rows])
    const [createForRowId, setCreateForRowId] = useState(null)
    const createService = useCreateRepairService()

    return (
        <Stack spacing={1}>
            {rows.length === 0 && (
                <Typography color="text.secondary" sx={sx.emptyText}>
                    Добавьте позицию.
                </Typography>
            )}

            {rows.map((row) => {
                const options = withCurrentRepairOption(servicesList, row.serviceId, row.service, 'Услуга')
                const selectedService = options.find((service) => service.id === row.serviceId) || null

                const rowErrors = serviceErrors[row.id] || {}

                return (
                    <Box key={row.id} sx={sx.row}>
                        <Box sx={sx.fields}>
                            <Autocomplete
                                fullWidth
                                size="small"
                                options={options}
                                value={selectedService}
                                disabled={disabled}
                                getOptionLabel={(option) => option?.name || ''}
                                isOptionEqualToValue={(option, value) => option.id === value.id}
                                getOptionDisabled={(option) =>
                                    selectedServiceIds.includes(option.id) && option.id !== row.serviceId
                                }
                                onChange={(_, newValue) =>
                                    onChange(row.id, {
                                        serviceId: newValue?.id || '',
                                    })
                                }
                                renderInput={(params) => (
                                    <TextField
                                        {...params}
                                        label="Услуга"
                                        placeholder="Начните вводить название"
                                        error={Boolean(rowErrors.serviceId)}
                                        helperText={rowErrors.serviceId || ''}
                                    />
                                )}
                                sx={sx.itemField}
                            />

                            <AddAction
                                title="Добавить услугу"
                                disabled={disabled}
                                onClick={() => setCreateForRowId(row.id)}
                            />

                            <TextField
                                size="small"
                                label="Кол-во"
                                required
                                value={row.quantity}
                                disabled={disabled}
                                onChange={(e) =>
                                    onChange(row.id, {
                                        quantity: e.target.value,
                                    })
                                }
                                error={Boolean(rowErrors.quantity)}
                                helperText={rowErrors.quantity || ''}
                                slotProps={{
                                    htmlInput: {
                                        inputMode: 'decimal',
                                    },
                                }}
                                sx={sx.quantityField}
                            />

                            <PriceField
                                size="small"
                                label="Цена"
                                required
                                value={row.price_per_item}
                                disabled={disabled}
                                onChange={(value) =>
                                    onChange(row.id, {
                                        price_per_item: value,
                                    })
                                }
                                error={Boolean(rowErrors.price_per_item)}
                                helperText={rowErrors.price_per_item || ''}
                                sx={sx.priceField}
                            />

                            <FormControlLabel
                                control={
                                    <Checkbox
                                        checked={Boolean(row.is_rebillable)}
                                        // Existing legacy marks can be removed but not added.
                                        disabled={disabled || (disableRebillable && !row.is_rebillable)}
                                        onChange={(e) =>
                                            onChange(row.id, {
                                                is_rebillable: e.target.checked,
                                            })
                                        }
                                    />
                                }
                                label="Перевыставить"
                                sx={sx.rebillableField}
                            />

                            <RepairRebillAmountField
                                row={row}
                                onChange={onChange}
                                error={rowErrors.rebill_amount}
                                disabled={disabled}
                            />

                            <Box sx={sx.deleteAction}>
                                <DeleteAction onClick={() => onRemove(row.id)} disabled={disabled} />
                            </Box>
                        </Box>
                    </Box>
                )
            })}

            <Divider />

            <Box sx={sx.totalFooter}>
                <Typography variant="h6">Итого услуги:</Typography>
                <Typography variant="h6" sx={sx.totalValue}>
                    {totalServicesPrice} руб.
                </Typography>

                <Typography variant="body2" color="text.secondary">
                    К перевыставлению: {totalServicesPriceRebillable} руб.
                </Typography>
            </Box>

            <ReferenceItemCreateDialog
                open={Boolean(createForRowId)}
                title="Добавить услугу"
                label="Наименование услуги"
                saving={createService.isPending}
                onCreate={(name) => createService.mutateAsync({ name })}
                errorMessage="Не удалось добавить услугу"
                onClose={() => setCreateForRowId(null)}
                onCreated={(created) => {
                    if (createForRowId) {
                        onChange(createForRowId, {
                            serviceId: created.id,
                        })
                    }

                    setCreateForRowId(null)
                }}
            />
        </Stack>
    )
}
