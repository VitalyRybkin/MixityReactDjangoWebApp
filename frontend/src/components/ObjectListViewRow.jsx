import { Link as RouterLink, useLocation, useNavigate } from 'react-router-dom'

import { Edit as EditIcon } from '@mui/icons-material'
import PhoneIcon from '@mui/icons-material/Phone'
import { Box, Link, Stack, TableCell, TableRow, Typography } from '@mui/material'

import { objectListViewRowSx as sx } from './ObjectListViewRow.styles.js'
import { Separator } from './ui/Separator.jsx'
import DeleteAction from './ui/buttons/DeleteAction.jsx'
import EditAction from './ui/buttons/EditAction.jsx'
import EmailLink from './ui/buttons/EmailLink.jsx'
import IconAction from './ui/buttons/IconAction.jsx'
import ViewAction from './ui/buttons/ViewAction.jsx'

const ObjectListViewRow = ({
    title,
    subtitle,
    address,
    email,
    phone,
    fileUrl,
    to,
    canEdit = true,
    onEdit,
    onDelete,
}) => {
    const navigate = useNavigate()
    const location = useLocation()
    const editActionProps = onEdit
        ? { onClick: onEdit }
        : { component: RouterLink, to: `${to.replace(/\/$/, '')}/edit`, state: { from: location.pathname } }

    return (
        <TableRow role="row" hover onClick={() => navigate(to)} sx={sx.row}>
            <TableCell role="cell" sx={sx.titleCell}>
                <Link
                    component={RouterLink}
                    to={to}
                    color="inherit"
                    underline="hover"
                    onClick={(event) => event.stopPropagation()}
                >
                    {title || 'Без названия'}
                </Link>
            </TableCell>

            <TableCell role="cell" sx={sx.detailsCell}>
                <Box sx={sx.details}>
                    {(subtitle || address) && (
                        <Box sx={sx.detailsRow}>
                            {subtitle && <Typography variant="body2">{subtitle}</Typography>}

                            {subtitle && address && <Separator />}

                            {address && <Typography variant="body2">{address}</Typography>}
                        </Box>
                    )}

                    {(email || phone || fileUrl) && (
                        <Box sx={sx.detailsRow}>
                            {email && (
                                <Box onClick={(event) => event.stopPropagation()}>
                                    <EmailLink email={email} />
                                </Box>
                            )}

                            {email && phone && <Separator />}

                            {phone && (
                                <Stack
                                    direction="row"
                                    alignItems="center"
                                    spacing={0.5}
                                    onClick={(event) => event.stopPropagation()}
                                >
                                    <Typography variant="body2">{phone}</Typography>

                                    <IconAction
                                        title="Позвонить"
                                        aria-label="Позвонить"
                                        onClick={() => {
                                            window.location.href = `tel:${phone}`
                                        }}
                                    >
                                        <PhoneIcon fontSize="small" />
                                    </IconAction>
                                </Stack>
                            )}

                            {(email || phone) && fileUrl && <Separator />}

                            {fileUrl && (
                                <Stack
                                    direction="row"
                                    alignItems="center"
                                    spacing={0.5}
                                    onClick={(event) => event.stopPropagation()}
                                >
                                    <Typography variant="body2">Схема проезда</Typography>

                                    <ViewAction
                                        title="Схема проезда"
                                        aria-label="Схема проезда"
                                        onClick={() => window.open(fileUrl, '_blank', 'noopener,noreferrer')}
                                    />
                                </Stack>
                            )}
                        </Box>
                    )}
                </Box>
            </TableCell>

            <TableCell role="cell" align="right" sx={sx.actionsCell} onClick={(event) => event.stopPropagation()}>
                <Stack direction="row" spacing={1} justifyContent="flex-end" sx={sx.actions}>
                    {canEdit && (
                        <EditAction aria-label="Изменить" icon={<EditIcon fontSize="small" />} {...editActionProps} />
                    )}

                    <DeleteAction aria-label="Удалить" onClick={onDelete} disabled={!onDelete} />
                </Stack>
            </TableCell>
        </TableRow>
    )
}

export default ObjectListViewRow
