import { useParams } from 'react-router-dom'

import LegalRequisitesDetails from '../../components/LegalRequisitesDetails.jsx'
import ObjectDetailWithContactList from '../../components/ObjectDetailWithContactList.jsx'
import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'
import { emailValue } from '../../utils/emailValue.jsx'

import { clientApiPaths } from './utils/clientApiPaths.js'

export default function ClientDetailPage() {
    const { id } = useParams()
    const { hasPermission } = useAuth()
    const clientId = Number(id)

    return (
        <ObjectDetailWithContactList
            id={id}
            label="Поставщик"
            canEditEntity={hasPermission(PERMISSIONS.clients.change)}
            editTo={(id) => `/clients/${id}/edit`}
            entityUrl={(id) => clientApiPaths.detail(id)}
            contactsUrl={(id) => clientApiPaths.contacts(id)}
            ownerType="client"
            ownerId={clientId}
            renderAside={({ entity }) => <LegalRequisitesDetails record={entity} />}
            fields={(c) => [
                { label: 'Наименование', value: c?.name },
                { label: 'Полное наименование', value: c?.organization },
                { label: 'Адрес', value: c?.address },
                { label: 'Телефон', value: c?.phone },
                { label: 'Email', value: emailValue(c?.email) },
            ]}
        />
    )
}
