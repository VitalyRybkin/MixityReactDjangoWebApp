import { Stack } from '@mui/material'
import { useParams } from 'react-router-dom'

import LegalRequisitesDetails from '../../components/LegalRequisitesDetails.jsx'
import ObjectDetailWithContactList from '../../components/ObjectDetailWithContactList.jsx'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { emailValue } from '../../utils/emailValue.jsx'

import CustomerDialog from './CustomerDialog.jsx'
import CustomerRentalContractsInline from './CustomerRentalContractsInline.jsx'
import { customerApiPaths } from './utils/customerApiPaths.js'

export default function CustomerDetailPage() {
    const { id } = useParams()
    const { hasPermission } = useAuth()
    const customerId = Number(id)

    return (
        <ObjectDetailWithContactList
            id={customerId}
            label="Заказчик"
            canEditEntity={hasPermission(PERMISSIONS.customers.change)}
            editTo={(id) => `/customers/${id}/edit`}
            entityUrl={(id) => customerApiPaths.detail(id)}
            contactsUrl={(id) => customerApiPaths.contacts(id)}
            ownerType="customer"
            ownerId={customerId}
            fields={(c) => [
                { label: 'Наименование', value: c?.name },
                { label: 'Полное наименование', value: c?.organization },
                { label: 'Адрес', value: c?.address },
                { label: 'Телефон', value: c?.phone },
                { label: 'Email', value: emailValue(c?.email) },
            ]}
            renderAside={({ entity }) => (
                <Stack spacing={4} sx={{ minWidth: 0 }}>
                    <CustomerRentalContractsInline customerId={customerId} />
                    <LegalRequisitesDetails record={entity} />
                </Stack>
            )}
            renderEditDialog={({ open, entity, onClose, onSaved }) => (
                <CustomerDialog open={open} mode="edit" initialData={entity} onClose={onClose} onSaved={onSaved} />
            )}
        />
    )
}
