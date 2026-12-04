import { useState } from 'react'

import { Box, Button, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle } from '@mui/material'

import { useQueryClient } from '@tanstack/react-query'

import ObjectListView from '../../components/ObjectListView.jsx'
import ObjectListViewRow from '../../components/ObjectListViewRow.jsx'
import ErrorState from '../../components/ui/ErrorState.jsx'
import AppSnackbar from '../../components/ui/feedback/AppSnackbar.jsx'
import ConfirmDialog from '../../components/ui/feedback/ConfirmDialog.jsx'
import useConfirm from '../../hooks/useConfirm.js'
import { useConfirmDelete } from '../../hooks/useConfirmDelete.js'
import useSnackbar from '../../hooks/useSnackbar.js'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'

import CustomerDialog from './CustomerDialog.jsx'
import { customerKeys, fetchCustomerDetail, useDeleteCustomer, useGetCustomers } from './utils/customers.queries.js'

export default function CustomersList() {
    const { data: customers = [], isPending, error, refetch } = useGetCustomers()
    const { hasPermission } = useAuth()
    const queryClient = useQueryClient()

    const deleteCustomer = useDeleteCustomer()
    const [dialog, setDialog] = useState({ open: false })
    const { confirm, askConfirm, closeConfirm, handleConfirm } = useConfirm()
    const { snack, showSnackbar, closeSnackbar } = useSnackbar()

    const confirmDelete = useConfirmDelete({
        askConfirm,
        showSnackbar,
    })

    const handleDeleteCustomer = (customer) => {
        confirmDelete({
            item: customer,
            mutateAsync: deleteCustomer.mutateAsync,
            refetch,
            title: 'Удалить заказчика?',
            text: (item) => `Вы действительно хотите удалить "${item.name}"?`,
            successMessage: 'Заказчик удален!',
        })
    }

    const closeDialog = () => setDialog((current) => ({ ...current, open: false }))

    const openEditDialog = async (customerId) => {
        const pending = { open: true, customerId }
        setDialog(pending)

        try {
            // The list response omits the customer's legal requisites.
            const customer = await queryClient.fetchQuery({
                queryKey: customerKeys.detail(customerId),
                queryFn: () => fetchCustomerDetail(customerId),
            })
            setDialog((current) => (current === pending ? { ...pending, customer } : current))
        } catch (loadError) {
            setDialog((current) => (current === pending ? { ...pending, loadError } : current))
        }
    }

    const handleCustomerSaved = () => {
        closeDialog()
        showSnackbar(dialog.customer ? 'Заказчик обновлён!' : 'Заказчик добавлен!', 'success')
    }

    const canEdit = hasPermission(PERMISSIONS.customers.change)
    const isEdit = dialog.customerId != null

    return (
        <>
            <ObjectListView
                title="Покупатели"
                items={customers}
                loading={isPending || deleteCustomer.isPending}
                error={error}
                onRetry={refetch}
                onAdd={() => setDialog({ open: true })}
                searchable
                searchPlaceholder="Поиск заказчика"
                getSearchText={(customer) =>
                    [customer.name, customer.organization, customer.address, customer.email, customer.phone]
                        .filter(Boolean)
                        .join(' ')
                }
                renderRow={(customer) => (
                    <ObjectListViewRow
                        title={customer.name}
                        subtitle={customer.organization}
                        address={customer.address}
                        email={customer.email}
                        phone={customer.phone}
                        to={`/customers/${customer.id}`}
                        canEdit={canEdit}
                        onEdit={() => openEditDialog(customer.id)}
                        onDelete={() => handleDeleteCustomer(customer)}
                    />
                )}
            />

            {isEdit && !dialog.customer ? (
                <Dialog open={dialog.open} onClose={closeDialog} fullWidth maxWidth="sm">
                    <DialogTitle>Редактировать заказчика</DialogTitle>
                    <DialogContent>
                        {dialog.loadError ? (
                            <ErrorState error={dialog.loadError} onRetry={() => openEditDialog(dialog.customerId)} />
                        ) : (
                            <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}>
                                <CircularProgress aria-label="Загрузка данных заказчика" />
                            </Box>
                        )}
                    </DialogContent>
                    <DialogActions>
                        <Button onClick={closeDialog}>Отмена</Button>
                    </DialogActions>
                </Dialog>
            ) : (
                <CustomerDialog
                    open={dialog.open}
                    mode={isEdit ? 'edit' : 'create'}
                    initialData={dialog.customer}
                    onClose={closeDialog}
                    onSaved={handleCustomerSaved}
                />
            )}

            <ConfirmDialog
                open={confirm.open}
                title={confirm.title}
                text={confirm.text}
                confirmText={confirm.confirmText}
                cancelText={confirm.cancelText}
                confirmColor={confirm.confirmColor}
                onClose={closeConfirm}
                onConfirm={handleConfirm}
            />

            <AppSnackbar open={snack.open} message={snack.message} severity={snack.severity} onClose={closeSnackbar} />
        </>
    )
}
