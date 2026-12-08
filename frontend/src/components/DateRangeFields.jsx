import { Box, TextField } from '@mui/material'

const dateFieldProps = {
    fullWidth: true,
    size: 'small',
    slotProps: {
        inputLabel: { shrink: true },
    },
}

export default function DateRangeFields({
    filters,
    onChange,
    onDateBlur,
    fromField = 'dateFrom',
    toField = 'dateTo',
    fromId = 'date-from',
    toId = 'date-to',
    fromLabel = 'С:',
    toLabel = 'По:',
}) {
    return (
        <Box
            sx={{
                display: 'flex',
                flexDirection: 'column',
                gap: 2,
            }}
        >
            <TextField
                id={fromId}
                name={fromField}
                label={fromLabel}
                type="date"
                value={filters?.[fromField] ?? ''}
                onChange={(event) => onChange(fromField, event.target.value)}
                onBlur={onDateBlur ? () => onDateBlur(fromField) : undefined}
                {...dateFieldProps}
                sx={{ mt: 2 }}
            />

            <TextField
                id={toId}
                name={toField}
                label={toLabel}
                type="date"
                value={filters?.[toField] ?? ''}
                onChange={(event) => onChange(toField, event.target.value)}
                onBlur={onDateBlur ? () => onDateBlur(toField) : undefined}
                {...dateFieldProps}
                sx={{ mt: 2 }}
            />
        </Box>
    )
}
