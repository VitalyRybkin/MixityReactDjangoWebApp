import React, { useEffect, useRef } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'

import { Alert, Box, CircularProgress, Paper, Stack, TextField, Typography } from '@mui/material'

import AppBreadcrumbs from '../../components/AppBreadcrumbs.jsx'
import LegalRequisitesFields from '../../components/LegalRequisitesFields.jsx'
import { legalRequisitesFormValues } from '../../components/legalRequisites.js'
import FormActions from '../../components/ui/FormActions.jsx'
import { useFormLogic } from '../../hooks/useEntityForm.js'
import { EMAIL_HINT } from '../../utils/email.js'

import { useCreateClient, useGetClient, useUpdateClient } from './utils/clients.queries.js'

const emptyForm = {
    name: '',
    organization: '',
    address: '',
    phone: '',
    email: '',
    ...legalRequisitesFormValues(),
}

export default function ClientFormPage() {
    const { id } = useParams()
    const isEdit = Boolean(id)
    const navigate = useNavigate()
    const location = useLocation()
    const backPath = location.state?.from || '/'

    const { data: client, isPending: loadingClient, error: loadError } = useGetClient(id)
    const createClient = useCreateClient()
    const updateClient = useUpdateClient()

    const saving = createClient.isPending || updateClient.isPending
    const initializedForRef = useRef(null)

    const { form, setForm, error, setError, phoneError, setPhoneError, emailError, setEmailError, onChange, onSubmit } =
        useFormLogic({
            isEdit,
            id,
            emptyForm,
            updateMutation: updateClient,
            createMutation: createClient,
            redirectPath: '/clients',
        })

    useEffect(() => {
        const recordKey = isEdit ? `edit:${id}` : 'create'
        if (initializedForRef.current === recordKey) return

        // A query can briefly expose previous-record data while the URL changes.
        // Initialize only once the requested entity is available.
        if (isEdit && (!client || (client.id != null && String(client.id) !== String(id)))) return

        initializedForRef.current = recordKey
        if (!isEdit) {
            setForm(emptyForm)
            setPhoneError('')
            setEmailError('')
            return
        }

        if (client) {
            setForm({
                name: client.name ?? '',
                organization: client.organization ?? '',
                address: client.address ?? '',
                phone: client.phone ?? '',
                email: client.email ?? '',
                ...legalRequisitesFormValues(client),
            })
            setPhoneError('')
            setEmailError('')
        }
    }, [client, id, isEdit, setForm, setPhoneError, setEmailError])

    useEffect(() => {
        if (loadError) {
            setError(loadError?.response?.data?.detail || 'Ошибка загрузки данных')
        }
    }, [loadError, setError])

    if (isEdit && loadingClient) return <CircularProgress />

    const canSubmit = !isEdit || String(client?.id) === String(id)
    const handleSubmit = (event) => {
        if (canSubmit) {
            void onSubmit(event)
        } else {
            event.preventDefault()
        }
    }

    return (
        <Box sx={{ p: 3, maxWidth: 700 }}>
            <AppBreadcrumbs dynamicLabels={{ id: client?.name }} />
            <Paper sx={{ p: 3, borderRadius: 3 }}>
                <Typography variant="h5" color="text.secondary" sx={{ mb: 2 }}>
                    {isEdit ? `Редактировать ${form.organization || ''}` : 'Создать поставщика'}
                </Typography>

                {error && (
                    <Alert severity="error" sx={{ mb: 2 }}>
                        {error}
                    </Alert>
                )}
                <Box component="form" onSubmit={handleSubmit}>
                    <Stack spacing={2}>
                        <TextField label="Наименование" value={form.name} onChange={onChange('name')} fullWidth />
                        <TextField
                            label="Наименование организации"
                            value={form.organization}
                            onChange={onChange('organization')}
                            fullWidth
                        />
                        <TextField label="Адрес" value={form.address} onChange={onChange('address')} fullWidth />
                        <TextField
                            label="Телефон"
                            value={form.phone}
                            onChange={onChange('phone')}
                            fullWidth
                            error={Boolean(phoneError)}
                            helperText={phoneError || 'Формат: +79991234567'}
                            placeholder="+79991234567"
                        />
                        <TextField
                            label="Эл. почта"
                            value={form.email}
                            onChange={onChange('email')}
                            error={Boolean(emailError)}
                            helperText={emailError || EMAIL_HINT}
                            placeholder="name@example.com"
                            fullWidth
                        />

                        <LegalRequisitesFields form={form} onChange={onChange} />

                        <FormActions saving={saving} submitDisabled={!canSubmit} onCancel={() => navigate(backPath)} />
                    </Stack>
                </Box>
            </Paper>
        </Box>
    )
}
