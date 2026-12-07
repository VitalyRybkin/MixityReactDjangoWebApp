import { useState } from 'react'

import {
    Alert,
    Autocomplete,
    Box,
    Button,
    Checkbox,
    Divider,
    FormControlLabel,
    Stack,
    TextField,
    Typography,
} from '@mui/material'

import PriceField from '../../../components/ui/PriceField.jsx'
import AddAction from '../../../components/ui/buttons/AddAction.jsx'
import DeleteAction from '../../../components/ui/buttons/DeleteAction.jsx'
import ReferenceItemCreateDialog from '../../../components/ui/dialogs/ReferenceItemCreateDialog.jsx'
import { useAuth } from '../../../pages/auth/context/useAuth.js'
import { repairRequestFormSx as sx } from '../../repairs/RepairRequestForm.styles.js'
import { rebillChanges } from '../utils/additionalServices.logic.js'
import {
    useAdditionalTransportServices,
    useCreateAdditionalTransportService,
} from '../utils/additionalServices.serviceCatalog.js'

const sectionSx = { ...sx.specificationSection, mt: 2 }
const headerSx = { ...sx.specificationHeader, alignItems: 'center', gap: 2, mb: 1 }
const rowSx = { py: 1.5, borderBottom: '1px solid', borderColor: 'divider', minWidth: 0 }

const fieldsSx = {
    display: 'grid',
    gridTemplateColumns: {
        xs: 'minmax(0, 1fr)',
        sm: 'repeat(2, minmax(0, 1fr))',
        lg: 'minmax(0, 2fr) minmax(0, .65fr) minmax(0, 1fr) minmax(0, 1.25fr) auto 36px',
    },
    alignItems: 'center',
    gap: 2,
    minWidth: 0,
}

export default function AdditionalServiceItems({ items, onChange, onAdd, onRemove, disabled }) {
    const { hasPermission } = useAuth()
    const [createRowId, setCreateRowId] = useState(null)
    const catalog = useAdditionalTransportServices()
    const createTransport = useCreateAdditionalTransportService()
    const options = catalog.data ?? []
    const selectedIds = new Set(items.map((item) => item.transport_service))
    const canCreateService = !disabled && hasPermission('additional_services.add_additionalservicerequest')

    return (
        <Box sx={sectionSx}>
            <Stack direction="row" sx={headerSx}>
                <Typography variant="h6" sx={sx.specificationGrandTotalValue}>
                    ТРАНСПОРТ
                </Typography>
                {!disabled && <AddAction title="Добавить позицию" onClick={onAdd} />}
            </Stack>

            <Divider sx={sx.divider} />

            {catalog.isError && (
                <Alert severity="warning" sx={{ my: 1 }}>
                    Не удалось загрузить транспортный справочник.{' '}
                    <Button size="small" onClick={() => catalog.refetch()}>
                        Повторить
                    </Button>
                </Alert>
            )}

            {items.length === 0 && (
                <Typography color="text.secondary" sx={{ py: 2 }}>
                    {disabled ? 'Нет позиций.' : 'Добавьте позицию.'}
                </Typography>
            )}

            {items.map((row) => {
                const matched = options.find((option) => String(option.id) === row.transport_service)
                // Keep the saved label when the catalog entry was renamed or archived.
                const selectedChoice = matched
                    ? { ...matched, name: row.name || matched.name }
                    : row.name
                      ? { id: row.transport_service || `legacy-${row.localId}`, name: row.name, historical: true }
                      : null
                const choices = selectedChoice?.historical ? [selectedChoice, ...options] : options

                return (
                    <Box key={row.localId} sx={rowSx}>
                        <Box sx={fieldsSx}>
                            <Stack direction="row" spacing={1} alignItems="center" sx={{ minWidth: 0 }}>
                                <Autocomplete
                                    fullWidth
                                    size="small"
                                    options={choices}
                                    value={selectedChoice}
                                    disabled={disabled || catalog.isLoading}
                                    getOptionLabel={(option) => option?.name || ''}
                                    isOptionEqualToValue={(option, value) => String(option.id) === String(value.id)}
                                    getOptionDisabled={(option) => {
                                        const id = String(option.id)
                                        return Boolean(option.historical) || (selectedIds.has(id) && id !== row.transport_service)
                                    }}
                                    onChange={(_, option) =>
                                        onChange(row.localId, {
                                            transport_service: option ? String(option.id) : '',
                                            name: option?.name || '',
                                        })
                                    }
                                    slotProps={{ listbox: { sx: { overflowWrap: 'anywhere' } } }}
                                    sx={{ minWidth: 0 }}
                                    renderInput={(params) => (
                                        <TextField
                                            {...params}
                                            label="Услуга"
                                            placeholder="Начните вводить название"
                                            title={row.name || undefined}
                                            required
                                            sx={{ '& .MuiFormLabel-asterisk': { display: 'none' } }}
                                        />
                                    )}
                                />
                                {canCreateService && (
                                    <AddAction
                                        title="Добавить транспортную услугу в справочник"
                                        onClick={() => setCreateRowId(row.localId)}
                                    />
                                )}
                            </Stack>

                            <TextField
                                label="Кол-во"
                                size="small"
                                value={row.quantity}
                                onChange={(event) => onChange(row.localId, { quantity: event.target.value })}
                                slotProps={{ htmlInput: { inputMode: 'decimal' } }}
                                disabled={disabled}
                                required
                                fullWidth
                            />

                            <PriceField
                                label="Цена"
                                size="small"
                                value={row.cost_per_unit}
                                onChange={(value) => onChange(row.localId, { cost_per_unit: value })}
                                disabled={disabled}
                                required
                                fullWidth
                            />

                            <PriceField
                                label="К перевыставлению, ₽"
                                size="small"
                                value={row.rebill_amount}
                                onChange={(value) => onChange(row.localId, { rebill_amount: value })}
                                disabled={disabled || !row.is_rebillable}
                                required={row.is_rebillable}
                                fullWidth
                            />

                            <FormControlLabel
                                control={
                                    <Checkbox
                                        checked={row.is_rebillable}
                                        disabled={disabled}
                                        onChange={(event) =>
                                            onChange(row.localId, rebillChanges(row, event.target.checked))
                                        }
                                    />
                                }
                                label="Перевыставить"
                                sx={{ m: 0 }}
                            />

                            {!disabled && (
                                <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
                                    <DeleteAction onClick={() => onRemove(row.localId)} />
                                </Box>
                            )}
                        </Box>
                    </Box>
                )
            })}

            <ReferenceItemCreateDialog
                open={createRowId !== null}
                title="Добавить транспортную услугу"
                label="Наименование транспортной услуги"
                saving={createTransport.isPending}
                onCreate={createTransport.mutateAsync}
                errorMessage="Не удалось добавить услугу."
                onClose={() => {
                    if (!createTransport.isPending) setCreateRowId(null)
                }}
                onCreated={(created) => {
                    if (createRowId !== null) {
                        onChange(createRowId, { transport_service: String(created.id), name: created.name })
                    }
                    setCreateRowId(null)
                }}
            />
        </Box>
    )
}
