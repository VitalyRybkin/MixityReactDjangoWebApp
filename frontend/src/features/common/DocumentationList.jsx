import { useRef, useState } from 'react'

import EmailIcon from '@mui/icons-material/Email'
import {
    Box,
    Button,
    ButtonBase,
    Checkbox,
    CircularProgress,
    Dialog,
    DialogActions,
    DialogContent,
    DialogTitle,
    Divider,
    Stack,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableRow,
    Typography,
} from '@mui/material'

import api from '../../api.js'
import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import PageHeader from '../../components/PageHeader.jsx'
import ErrorState from '../../components/ui/ErrorState.jsx'
import DownloadAction from '../../components/ui/buttons/DownloadAction.jsx'
import IconAction from '../../components/ui/buttons/IconAction.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import useSnackbar from '../../hooks/useSnackbar.js'
import { entityTableListSx as listSx } from '../../styles/entityTableList.styles.js'

import { documentationListSx as sx } from './DocumentationList.styles.js'
import { createDocumentationShareLinks, fetchDocumentationDetail, useGetDocumentation } from './common.queries.js'
import { documentationApiPaths } from './documentationApiPaths.js'
import { prepareDocumentationEmail } from './documentationEmail.js'

export default function DocumentationListPage() {
    const { data: documentation = [], isPending, error, refetch } = useGetDocumentation()

    const normalizedDocs = documentation.map((doc) => ({
        ...doc,
        tags: Array.isArray(doc.tag) ? doc.tag : doc.tag ? [doc.tag] : [],
    }))

    const uniqueTags = [...new Set(normalizedDocs.flatMap((doc) => doc.tags))]
    const [selectedDocs, setSelectedDocs] = useState([])

    const handleSelect = (id) => {
        setSelectedDocs((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]))
    }

    const [downloadLoading, setDownloadLoading] = useState(false)
    const [emailPreparing, setEmailPreparing] = useState(false)
    const [preparedEmail, setPreparedEmail] = useState(null)
    const emailInFlight = useRef(false)
    const emailLabel = emailPreparing ? 'Подготовка ссылок…' : 'Отправить'

    const { snack, showSnackbar, closeSnackbar } = useSnackbar()

    const handleDownloadAll = async () => {
        if (!selectedDocs.length) return

        setDownloadLoading(true)

        try {
            const response = await api.post(
                documentationApiPaths.downloadZip(),
                { ids: selectedDocs },
                { responseType: 'blob' },
            )

            const blob = new Blob([response.data], { type: 'application/zip' })
            const url = window.URL.createObjectURL(blob)

            const link = document.createElement('a')
            link.href = url
            link.download = 'documents.zip'
            document.body.appendChild(link)
            link.click()
            document.body.removeChild(link)

            window.URL.revokeObjectURL(url)
        } catch {
            showSnackbar('Не удалось скачать документы.', 'error')
        } finally {
            setDownloadLoading(false)
        }
    }

    const handleViewDocument = async (doc) => {
        try {
            const blob = await fetchDocumentationDetail(doc.id)
            const blobUrl = URL.createObjectURL(blob)

            window.open(blobUrl, '_blank', 'noopener,noreferrer')

            setTimeout(() => {
                URL.revokeObjectURL(blobUrl)
            }, 60_000)
        } catch {
            showSnackbar('Не удалось открыть документ.', 'error')
        }
    }

    const handleSendEmail = async () => {
        if (!selectedDocs.length || emailInFlight.current) return

        emailInFlight.current = true
        setEmailPreparing(true)
        const ids = [...selectedDocs]
        try {
            const share = await createDocumentationShareLinks(ids)
            setPreparedEmail(prepareDocumentationEmail(share, ids))
        } catch {
            showSnackbar('Не удалось подготовить ссылки для отправки. Попробуйте снова.', 'error')
        } finally {
            emailInFlight.current = false
            setEmailPreparing(false)
        }
    }

    return (
        <Box sx={listSx.responsivePage}>
            <AppBreadcrumbs />

            <PageHeader
                title="Документация"
                actions={
                    <Stack direction="row" sx={sx.headerActions}>
                        <IconAction
                            title={emailLabel}
                            aria-label={emailLabel}
                            onClick={handleSendEmail}
                            disabled={!selectedDocs.length || emailPreparing}
                        >
                            <EmailIcon fontSize="small" />
                        </IconAction>
                        <DownloadAction
                            aria-label="Скачать"
                            aria-busy={downloadLoading}
                            loading={downloadLoading}
                            disabled={!selectedDocs.length}
                            onClick={handleDownloadAll}
                        />
                    </Stack>
                }
            />

            <Divider sx={listSx.divider} />
            {error ? (
                <ErrorState error={error} onRetry={refetch} loading={isPending} />
            ) : isPending ? (
                <Box sx={listSx.loading}>
                    <CircularProgress />
                </Box>
            ) : (
                <TableContainer>
                    <Table role="table" aria-label="Документация" sx={sx.table}>
                        {uniqueTags.map((tag) => {
                            const filteredDocs = normalizedDocs.filter((doc) => doc.tags.includes(tag))
                            const allSelectedInTag = filteredDocs.every((d) => selectedDocs.includes(d.id))
                            const someSelectedInTag = filteredDocs.some((d) => selectedDocs.includes(d.id))

                            if (filteredDocs.length === 0) return null

                            return (
                                <TableBody key={tag} role="rowgroup" sx={sx.group}>
                                    <TableRow role="row" sx={sx.tagRow}>
                                        <TableCell role="cell" padding="checkbox" sx={sx.checkboxCell}>
                                            <Checkbox
                                                indeterminate={someSelectedInTag && !allSelectedInTag}
                                                checked={allSelectedInTag}
                                                slotProps={{ input: { 'aria-label': `Выбрать все документы: ${tag}` } }}
                                                onChange={() => {
                                                    const ids = filteredDocs.map((d) => d.id)
                                                    if (allSelectedInTag) {
                                                        setSelectedDocs((prev) =>
                                                            prev.filter((id) => !ids.includes(id)),
                                                        )
                                                    } else {
                                                        setSelectedDocs((prev) =>
                                                            Array.from(new Set([...prev, ...ids])),
                                                        )
                                                    }
                                                }}
                                            />
                                        </TableCell>
                                        <TableCell
                                            component="th"
                                            scope="rowgroup"
                                            role="rowheader"
                                            colSpan={2}
                                            sx={sx.tagCell}
                                        >
                                            {tag}
                                        </TableCell>
                                    </TableRow>
                                    {filteredDocs.map((doc) => (
                                        <TableRow
                                            key={doc.id}
                                            role="row"
                                            hover
                                            onClick={() => handleViewDocument(doc)}
                                            sx={sx.documentRow}
                                        >
                                            <TableCell
                                                role="cell"
                                                padding="checkbox"
                                                sx={[sx.checkboxCell, Boolean(doc.status) && sx.documentCheckboxCell]}
                                            >
                                                <Checkbox
                                                    checked={selectedDocs.includes(doc.id)}
                                                    slotProps={{
                                                        input: {
                                                            'aria-label': `Выбрать документ: ${doc.title || 'Без названия'}`,
                                                        },
                                                    }}
                                                    onChange={(e) => {
                                                        e.stopPropagation()
                                                        handleSelect(doc.id)
                                                    }}
                                                    onClick={(e) => e.stopPropagation()}
                                                />
                                            </TableCell>
                                            <TableCell role="cell" sx={sx.titleCell}>
                                                <ButtonBase
                                                    sx={sx.documentButton}
                                                    onClick={(event) => {
                                                        event.stopPropagation()
                                                        handleViewDocument(doc)
                                                    }}
                                                >
                                                    {doc.title || 'Без названия'}
                                                </ButtonBase>
                                            </TableCell>
                                            <TableCell
                                                role="cell"
                                                sx={[sx.statusCell, !doc.status && sx.missingStatus]}
                                            >
                                                {doc.status || '-'}
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            )
                        })}
                    </Table>
                </TableContainer>
            )}

            <Dialog open={Boolean(preparedEmail)} onClose={() => setPreparedEmail(null)}>
                <DialogTitle>Отправить документацию</DialogTitle>
                <DialogContent>
                    <Typography>Ссылки действуют до {preparedEmail?.expiresAt.toLocaleString('ru-RU')}.</Typography>
                </DialogContent>
                <DialogActions>
                    <Button onClick={() => setPreparedEmail(null)}>Отмена</Button>
                    <Button component="a" href={preparedEmail?.href}>
                        Открыть письмо
                    </Button>
                </DialogActions>
            </Dialog>

            <AppSnackbar open={snack.open} message={snack.message} severity={snack.severity} onClose={closeSnackbar} />
        </Box>
    )
}
