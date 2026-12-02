import { useId, useRef, useState } from 'react'

import {
    Alert,
    Button,
    Dialog,
    DialogActions,
    DialogContent,
    DialogTitle,
    FormHelperText,
    Stack,
    TextField,
    Typography,
} from '@mui/material'

import { saveAs } from 'file-saver'

import AppSelectField from '../../components/AppSelectField.jsx'
import { formatDate } from '../../pages/utils/orders.date-filters.js'
import { firstError } from '../../utils/apiError.js'
import { useGetClients } from '../clients/utils/clients.queries.js'

import { usePrintRepairAgreement } from './utils/repair.queries.js'

export default function RepairAgreementPrintDialog({ request, onClose, onPrinted }) {
    const formId = useId()
    const savedClaimantId = request.agreement_claimant == null ? '' : String(request.agreement_claimant)
    const [agreementDate, setAgreementDate] = useState(() => request.agreement_date || formatDate(new Date()))
    const [claimantId, setClaimantId] = useState(savedClaimantId)
    const [error, setError] = useState('')
    const [claimantError, setClaimantError] = useState('')
    const submitting = useRef(false)
    const printAgreement = usePrintRepairAgreement()
    const pending = printAgreement.isPending

    const clients = useGetClients({ refetchOnMount: 'always', retry: false })
    const loadingClients = clients.isPending || (clients.isFetching && !clients.isFetchedAfterMount)
    const activeClients = (loadingClients || clients.isError ? [] : (clients.data ?? []))
        .filter((client) => client.isActive !== false)
        .map((client) => ({ id: String(client.id), name: client.name }))
    const options = [...activeClients]
    if (savedClaimantId && !options.some((client) => client.id === savedClaimantId)) {
        const name = request.agreement_claimant_name || `Клиент №${savedClaimantId}`
        options.unshift({
            id: savedClaimantId,
            name: clients.isSuccess && !loadingClients ? `${name} (архив)` : name,
        })
    }
    const canSubmit =
        !pending &&
        !loadingClients &&
        clients.isSuccess &&
        Boolean(agreementDate && claimantId) &&
        options.some((client) => client.id === claimantId)

    const handleClaimantChange = (nextValue) => {
        setClaimantId(nextValue)
        setClaimantError('')
    }

    const handleClose = () => {
        if (!submitting.current && !pending) onClose()
    }

    const handleSubmit = async (event) => {
        event.preventDefault()
        if (!canSubmit || submitting.current) return

        submitting.current = true
        setError('')
        setClaimantError('')
        try {
            const { blob, filename } = await printAgreement.mutateAsync({
                id: request.id,
                payload: { agreement_date: agreementDate, agreement_claimant: Number(claimantId) },
            })
            saveAs(blob, filename)
            onPrinted()
        } catch (err) {
            const fieldError = err.response?.data?.errors?.agreement_claimant
            if (fieldError) {
                setClaimantError(Array.isArray(fieldError) ? fieldError.join(' ') : String(fieldError))
            } else {
                setError(err.response?.data?.messages?.[0] || firstError(err))
            }
        } finally {
            submitting.current = false
        }
    }

    return (
        <Dialog
            open
            fullWidth
            maxWidth="sm"
            aria-labelledby={`${formId}-title`}
            onClose={handleClose}
            disableEscapeKeyDown={pending}
        >
            <DialogTitle id={`${formId}-title`}>Печать соглашения</DialogTitle>
            <DialogContent>
                <Stack component="form" id={formId} onSubmit={handleSubmit} spacing={2} sx={{ mt: 1 }}>
                    <Typography>
                        {request.agreement_number != null
                            ? `Номер соглашения: № ${request.agreement_number}`
                            : 'Номер соглашения будет присвоен автоматически при первой печати.'}
                    </Typography>
                    {error && <Alert severity="error">{error}</Alert>}
                    {clients.isError && (
                        <Alert
                            severity="error"
                            action={
                                <Button onClick={() => clients.refetch()} disabled={clients.isFetching || pending}>
                                    Повторить
                                </Button>
                            }
                        >
                            Не удалось загрузить список клиентов. {firstError(clients.error)}
                        </Alert>
                    )}
                    <TextField
                        label="Дата соглашения"
                        type="date"
                        value={agreementDate}
                        onChange={(event) => setAgreementDate(event.target.value)}
                        slotProps={{ inputLabel: { shrink: true } }}
                        size="small"
                        disabled={pending}
                        required
                        fullWidth
                    />
                    <Stack spacing={0}>
                        <AppSelectField
                            id={`${formId}-claimant`}
                            label="Потерпевший"
                            value={claimantId}
                            onChange={handleClaimantChange}
                            options={options}
                            searchable
                            loading={loadingClients}
                            disabled={pending || loadingClients || clients.isError}
                            loadingText="Загрузка клиентов..."
                            noOptionsText="Нет доступных клиентов"
                        />
                        {claimantError && (
                            <FormHelperText id={`${formId}-claimant-error`} error role="alert" sx={{ ml: 2 }}>
                                {claimantError}
                            </FormHelperText>
                        )}
                    </Stack>
                </Stack>
            </DialogContent>
            <DialogActions>
                <Button onClick={handleClose} disabled={pending}>
                    Отмена
                </Button>
                <Button type="submit" form={formId} variant="contained" disabled={!canSubmit}>
                    {pending ? 'Подготовка PDF...' : 'Скачать PDF'}
                </Button>
            </DialogActions>
        </Dialog>
    )
}
