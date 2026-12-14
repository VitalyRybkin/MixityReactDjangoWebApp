import { useMemo, useState } from 'react'

import { Autocomplete, Box, Checkbox, Divider, FormControlLabel, Stack, TextField, Typography } from '@mui/material'

import PriceField from '../../../components/ui/PriceField.jsx'
import AddAction from '../../../components/ui/buttons/AddAction.jsx'
import DeleteAction from '../../../components/ui/buttons/DeleteAction.jsx'
import ReferenceItemCreateDialog from '../../../components/ui/dialogs/ReferenceItemCreateDialog.jsx'
import { withCurrentRepairOption } from '../utils/repair.form.mappers.js'
import { useCreateSparePart } from '../utils/repair.parts.queries.js'

import RepairRebillAmountField from './RepairRebillAmountField.jsx'
import { repairSpecificationListSx as sx } from './RepairSpecificationList.styles.js'

export default function RepairSpecificationPartsList({
    rows,
    disabled,
    disableRebillable = false,
    partErrors = {},
    partsList,
    onChange,
    onRemove,
    totalPartsPrice,
    totalPartsPriceRebillable,
}) {
    const selectedPartIds = useMemo(() => rows.map((row) => row.partId).filter(Boolean), [rows])
    const createPart = useCreateSparePart()
    const [createForRowId, setCreateForRowId] = useState(null)

    return (
        <Stack spacing={1}>
            {rows.length === 0 && (
                <Typography color="text.secondary" sx={sx.emptyText}>
                    Добавьте позицию.
                </Typography>
            )}

            {rows.map((row) => {
                const options = withCurrentRepairOption(partsList, row.partId, row.part, 'Запчасть')
                const selectedPart = options.find((part) => part.id === row.partId) || null

                const rowErrors = partErrors[row.id] || {}

                return (
                    <Box key={row.id} sx={sx.row}>
                        <Box sx={sx.fields}>
                            <Autocomplete
                                fullWidth
                                size="small"
                                options={options}
                                value={selectedPart}
                                disabled={disabled}
                                getOptionLabel={(option) => option?.name || ''}
                                isOptionEqualToValue={(option, value) => option.id === value.id}
                                getOptionDisabled={(option) =>
                                    selectedPartIds.includes(option.id) && option.id !== row.partId
                                }
                                onChange={(_, newValue) =>
                                    onChange(row.id, {
                                        partId: newValue?.id || '',
                                    })
                                }
                                renderInput={(params) => (
                                    <TextField
                                        {...params}
                                        label="Запчасть"
                                        placeholder="Начните вводить название"
                                        error={Boolean(rowErrors.partId)}
                                        helperText={rowErrors.partId || ''}
                                    />
                                )}
                                sx={sx.itemField}
                            />

                            <AddAction
                                title="Добавить запчасть в справочник"
                                disabled={disabled}
                                onClick={() => setCreateForRowId(row.id)}
                            />

                            <TextField
                                size="small"
                                label="Кол-во"
                                type="number"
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
                                        min: 1,
                                        step: 'any',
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
                <Typography variant="h6">Итого запчасти:</Typography>

                <Typography variant="h6" sx={sx.totalValue}>
                    {totalPartsPrice} руб.
                </Typography>

                <Typography variant="body2" color="text.secondary">
                    К перевыставлению: {totalPartsPriceRebillable} руб.
                </Typography>
            </Box>

            <ReferenceItemCreateDialog
                open={Boolean(createForRowId)}
                title="Добавить запчасть"
                label="Наименование запчасти"
                saving={createPart.isPending}
                onCreate={(name) => createPart.mutateAsync({ name })}
                errorMessage="Не удалось добавить запчасть"
                onClose={() => setCreateForRowId(null)}
                onCreated={(created) => {
                    if (createForRowId) {
                        onChange(createForRowId, {
                            partId: created.id,
                        })
                    }

                    setCreateForRowId(null)
                }}
            />
        </Stack>
    )
}
