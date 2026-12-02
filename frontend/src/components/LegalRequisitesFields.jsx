import { Box, Divider, Stack, TextField, Typography } from '@mui/material'

import { legalRequisitesGroups } from './legalRequisites.js'

export default function LegalRequisitesFields({ form, onChange }) {
    return (
        <Stack component="section" aria-label="Юридические и банковские реквизиты" spacing={1.5}>
            <Divider />
            <Typography component="h2" variant="subtitle1">
                Юридические и банковские реквизиты
            </Typography>

            {legalRequisitesGroups.map(({ title, fields }) => (
                <Stack key={title} spacing={1} role="group" aria-label={title}>
                    <Typography component="h3" variant="subtitle2">
                        {title}
                    </Typography>
                    <Box
                        sx={{
                            display: 'grid',
                            gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))' },
                            gap: 1.5,
                        }}
                    >
                        {fields.map(([field, label]) => (
                            <TextField
                                key={field}
                                name={field}
                                label={label}
                                type="text"
                                size="small"
                                value={form[field]}
                                onChange={onChange(field)}
                                sx={field === 'legal_address' ? { gridColumn: '1 / -1' } : undefined}
                                fullWidth
                            />
                        ))}
                    </Box>
                </Stack>
            ))}
        </Stack>
    )
}
