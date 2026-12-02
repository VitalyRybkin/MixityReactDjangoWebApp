import { Box, Stack, Typography } from '@mui/material'

import { objectDetailWithContactListSx as detailSx } from './ObjectDetailWithContactList.styles.js'
import { legalRequisitesGroups } from './legalRequisites.js'

const isFilled = (value) => value != null && String(value).trim() !== ''

/** Read-only requisites using the same label/value typography as the main details column. */
export default function LegalRequisitesDetails({ record }) {
    const populatedGroups = legalRequisitesGroups
        .map(({ title, fields }) => ({
            title,
            fields: fields.filter(([name]) => isFilled(record?.[name])),
        }))
        .filter(({ fields }) => fields.length > 0)

    return (
        <Box component="section" aria-label="Юридические и банковские реквизиты" sx={{ minWidth: 0 }}>
            <Typography variant="body2" sx={detailSx.fieldLabel}>
                Юридические и банковские реквизиты
            </Typography>

            {populatedGroups.length === 0 ? (
                <Typography variant="h6" sx={detailSx.fieldValue}>
                    —
                </Typography>
            ) : (
                <Stack spacing={2.5} sx={{ mt: 2 }}>
                    {populatedGroups.map(({ title, fields }) => (
                        <Box key={title} component="section" role="group" aria-label={title}>
                            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
                                {title}
                            </Typography>
                            <Box
                                sx={{
                                    display: 'grid',
                                    gridTemplateColumns: { xs: 'minmax(0, 1fr)', sm: 'repeat(2, minmax(0, 1fr))' },
                                    columnGap: 3,
                                    rowGap: 2.5,
                                }}
                            >
                                {fields.map(([name, label]) => (
                                    <Box
                                        key={name}
                                        sx={{ minWidth: 0, ...(name === 'legal_address' ? { gridColumn: '1 / -1' } : {}) }}
                                    >
                                        <Typography variant="body2" sx={detailSx.fieldLabel}>
                                            {label}
                                        </Typography>
                                        <Typography variant="h6" sx={[detailSx.fieldValue, { overflowWrap: 'anywhere' }]}>
                                            {record[name]}
                                        </Typography>
                                    </Box>
                                ))}
                            </Box>
                        </Box>
                    ))}
                </Stack>
            )}
        </Box>
    )
}
