import {
    Box,
    Card,
    Divider,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    Typography,
    useMediaQuery,
    useTheme,
} from '@mui/material'

import ContactsListRow from './ContactsListRow.jsx'
import AddAction from './ui/buttons/AddAction.jsx'

const tableHeaders = ['Имя', 'Фамилия', 'Должность', 'Email', 'Телефоны', '']

const ContactsListView = ({ contacts, onAdd, onEdit, onDelete, onDeletePhone, isDeletingContact, isDeletingPhone }) => {
    const theme = useTheme()
    const compact = useMediaQuery(theme.breakpoints.down('md'))
    const rows = contacts?.map((contact) => (
        <ContactsListRow
            key={contact.id}
            contact={contact}
            compact={compact}
            onEdit={onEdit}
            onDelete={onDelete}
            onDeletePhone={onDeletePhone}
            isDeletingContact={isDeletingContact}
            isDeletingPhone={isDeletingPhone}
        />
    ))

    return (
        <Card component="section" aria-label="Контакты" variant="outlined" sx={{ width: '100%', borderRadius: 1 }}>
            <Box
                sx={{
                    p: { xs: 1.5, sm: 2, md: 3 },
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                }}
            >
                <Typography
                    component="h2"
                    variant="subtitle1"
                    sx={{ color: 'text.secondary', fontWeight: 700, textTransform: 'uppercase', fontSize: '0.9rem' }}
                >
                    Контакты
                </Typography>

                <AddAction
                    aria-label="Добавить контакт"
                    onClick={() => onAdd()}
                    sx={{ minWidth: { xs: 44, md: 'auto' }, minHeight: { xs: 44, md: 'auto' } }}
                />
            </Box>

            <Divider />

            {!rows?.length ? (
                <Typography color="text.secondary" align="center" sx={{ p: 3 }}>
                    Список контактов пуст
                </Typography>
            ) : compact ? (
                <Box component="ul" role="list" sx={{ listStyle: 'none', m: 0, p: 0 }}>
                    {rows}
                </Box>
            ) : (
                <TableContainer>
                    <Table aria-label="Контакты">
                        <TableHead sx={{ bgcolor: 'action.hover' }}>
                            <TableRow>
                                {tableHeaders.map((head) => (
                                    <TableCell
                                        key={head}
                                        sx={{
                                            fontWeight: 700,
                                            color: 'text.secondary',
                                            fontSize: '0.75rem',
                                            verticalAlign: 'middle',
                                        }}
                                    >
                                        {head.toUpperCase()}
                                    </TableCell>
                                ))}
                            </TableRow>
                        </TableHead>
                        <TableBody>{rows}</TableBody>
                    </Table>
                </TableContainer>
            )}
        </Card>
    )
}

export default ContactsListView
