import { Box, TextField } from '@mui/material'

import { repairRequestFormSx as sx } from '../RepairRequestForm.styles.js'

export default function RepairRequestDescription({ form, onChange, disabled }) {
    return (
        <Box sx={sx.descriptionColumn}>
            <TextField
                value={form.description || ''}
                onChange={onChange('description')}
                label="Описание заявки"
                disabled={disabled}
                multiline
                fullWidth
                sx={sx.descriptionHalf}
            />

            <TextField
                value={form.inspection_description || ''}
                onChange={onChange('inspection_description')}
                label="Описание после выезда мастера"
                disabled={disabled}
                multiline
                fullWidth
                sx={sx.descriptionHalf}
            />

            <TextField
                value={form.closing_description || ''}
                onChange={onChange('closing_description')}
                label="Описание при закрытии"
                multiline
                fullWidth
                disabled={disabled || form.status !== 'closed'}
                sx={sx.descriptionHalf}
            />
        </Box>
    )
}
