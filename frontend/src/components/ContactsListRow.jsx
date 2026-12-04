import { Edit as EditIcon } from '@mui/icons-material'
import { Box, Stack, TableCell, TableRow, Typography } from '@mui/material'

import ContactsListRowPhoneCard from './ContactsListRowPhoneCard.jsx'
import DeleteAction from './ui/buttons/DeleteAction.jsx'
import EditAction from './ui/buttons/EditAction.jsx'
import EmailLink from './ui/buttons/EmailLink.jsx'

const ContactsListRow = ({ contact, compact, onEdit, onDelete, onDeletePhone, isDeletingContact, isDeletingPhone }) => {
    const contactId = contact.id
    const phoneNumbers = contact.phoneNumbers ?? []
    const deletingContact = isDeletingContact(contactId)
    // Editing snapshots the entire contact, including phoneNumbers. Do not open
    // Edit while a full-array phone deletion is in flight.
    const isDeletingAnyPhone = phoneNumbers.some((phone) => isDeletingPhone(contactId, phone.phoneNumber))
    const isRowBusy = deletingContact || isDeletingAnyPhone
    const email = contact.email && <EmailLink email={contact.email} />
    const phones = (
        <ContactsListRowPhoneCard
            contactId={contactId}
            phoneNumbers={phoneNumbers}
            onDeletePhone={onDeletePhone}
            isDeletingPhone={isDeletingPhone}
            isDeletingContact={deletingContact}
        />
    )
    const actions = (
        <Stack direction="row" spacing={1} justifyContent="flex-end">
            <EditAction
                aria-label="Изменить контакт"
                disabled={isRowBusy}
                onClick={() => onEdit(contact)}
                icon={<EditIcon fontSize="small" />}
            />
            <DeleteAction aria-label="Удалить контакт" onClick={() => onDelete(contactId)} disabled={isRowBusy} />
        </Stack>
    )

    if (compact) {
        const name = [contact.firstName, contact.lastName].filter(Boolean).join(' ')

        return (
            <Stack
                component="li"
                sx={{
                    p: { xs: 1.5, sm: 2 },
                    gap: 1,
                    overflowWrap: 'anywhere',
                    '&:not(:last-child)': { borderBottom: '1px solid', borderColor: 'divider' },
                    '& .MuiIconButton-root': { minWidth: 44, minHeight: 44 },
                }}
            >
                <Box>
                    <Typography component="h3" variant="h6">
                        {name || 'Без имени'}
                    </Typography>
                    {contact.position && (
                        <Typography variant="body2" color="text.secondary">
                            {contact.position}
                        </Typography>
                    )}
                </Box>
                {email}
                {phoneNumbers.length > 0 && phones}
                {actions}
            </Stack>
        )
    }

    return (
        <TableRow hover sx={{ overflowWrap: 'anywhere' }}>
            <TableCell>{contact.firstName || '—'}</TableCell>
            <TableCell>{contact.lastName || '—'}</TableCell>
            <TableCell>{contact.position || '—'}</TableCell>

            <TableCell>{email || '—'}</TableCell>
            <TableCell sx={{ minWidth: 180, py: 1 }}>{phones}</TableCell>
            <TableCell align="right">{actions}</TableCell>
        </TableRow>
    )
}

export default ContactsListRow
