import DeleteIcon from '@mui/icons-material/Delete'
import { Chip, Stack, Tooltip } from '@mui/material'

export default function ContactsListRowPhoneCard({
    contactId,
    phoneNumbers,
    onDeletePhone,
    isDeletingContact,
    isDeletingPhone,
}) {
    const deletingContact = typeof isDeletingContact === 'function' ? isDeletingContact(contactId) : !!isDeletingContact

    return (
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {(phoneNumbers ?? []).map((phone) => {
                const number = phone.phoneNumber

                const deletingThisPhone =
                    typeof isDeletingPhone === 'function' ? isDeletingPhone(contactId, number) : false

                const disabled = deletingContact || deletingThisPhone

                return (
                    <Chip
                        key={number}
                        label={number}
                        variant="outlined"
                        size="small"
                        onDelete={disabled ? undefined : () => onDeletePhone?.(contactId, number)}
                        deleteIcon={
                            <Tooltip title="Удалить">
                                <DeleteIcon fontSize="small" color="error" />
                            </Tooltip>
                        }
                        sx={{
                            height: 'auto',
                            minHeight: { xs: 44, md: 32 },
                            px: 0.5,
                            borderRadius: 0.75,
                            '& .MuiChip-label': {
                                minWidth: 0,
                                whiteSpace: 'normal',
                                overflowWrap: 'anywhere',
                            },
                            '& .MuiChip-deleteIcon': {
                                flexShrink: 0,
                                width: { xs: 44, md: 18 },
                                height: { xs: 44, md: 18 },
                                p: { xs: 1.5, md: 0 },
                                mr: { xs: 0, md: '5px' },
                                color: 'error.main',
                                '&:hover': {
                                    color: 'error.dark',
                                },
                            },
                        }}
                    />
                )
            })}
        </Stack>
    )
}
