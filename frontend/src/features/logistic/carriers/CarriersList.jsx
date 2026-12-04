import { useState } from 'react'

import ObjectListView from '../../../components/ObjectListView.jsx'
import ObjectListViewRow from '../../../components/ObjectListViewRow.jsx'
import AppSnackbar from '../../../components/ui/feedback/AppSnackbar.jsx'
import ConfirmDialog from '../../../components/ui/feedback/ConfirmDialog.jsx'
import useConfirm from '../../../hooks/useConfirm.js'
import { useConfirmDelete } from '../../../hooks/useConfirmDelete.js'
import useSnackbar from '../../../hooks/useSnackbar.js'
import { useAuth } from '../../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../../pages/auth/permissions.js'

import CarrierDialog from './CarrierDialog.jsx'
import { useDeleteCarrier, useGetCarriers } from './utils/carriers.queries.js'

export default function CarriersList() {
    const { data: carriers = [], isPending, error, refetch } = useGetCarriers()
    const { hasPermission } = useAuth()

    const deleteCarrier = useDeleteCarrier()
    const [dialog, setDialog] = useState({ open: false, carrier: null })
    const { confirm, askConfirm, closeConfirm, handleConfirm } = useConfirm()
    const { snack, showSnackbar, closeSnackbar } = useSnackbar()

    const confirmDelete = useConfirmDelete({
        askConfirm,
        showSnackbar,
    })

    const handleDeleteCarrier = (carrier) => {
        confirmDelete({
            item: carrier,
            mutateAsync: deleteCarrier.mutateAsync,
            refetch,
            title: 'Удалить перевозчика?',
            text: (item) => `Вы действительно хотите удалить "${item.name}"?`,
            successMessage: 'Перевозчик удален!',
        })
    }

    const closeDialog = () => setDialog((current) => ({ ...current, open: false }))

    const handleCarrierSaved = () => {
        closeDialog()
        showSnackbar(dialog.carrier ? 'Перевозчик обновлён!' : 'Перевозчик добавлен!', 'success')
    }

    const canEdit = hasPermission(PERMISSIONS.carriers.change)

    return (
        <>
            <ObjectListView
                title="Грузоперевозчики"
                items={carriers}
                loading={isPending || deleteCarrier.isPending}
                error={error}
                onRetry={refetch}
                onAdd={() => setDialog({ open: true, carrier: null })}
                renderRow={(carrier) => (
                    <ObjectListViewRow
                        title={carrier.name}
                        subtitle={carrier.organization}
                        address={carrier.address}
                        email={carrier.email}
                        phone={carrier.phone}
                        to={`/carriers/${carrier.id}`}
                        canEdit={canEdit}
                        onEdit={() => setDialog({ open: true, carrier })}
                        onDelete={() => handleDeleteCarrier(carrier)}
                    />
                )}
            />

            <CarrierDialog
                open={dialog.open}
                mode={dialog.carrier ? 'edit' : 'create'}
                initialData={dialog.carrier}
                onClose={closeDialog}
                onSaved={handleCarrierSaved}
            />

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
