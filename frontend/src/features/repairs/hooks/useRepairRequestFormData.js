import { useEffect, useRef, useState } from 'react'

import { getRepairRelationId } from '../utils/repair.form.mappers.js'
import { createEmptyRequestForm } from '../utils/request.form.constants.js'

const takeSnapshot = (form, specifications) => ({
    form: JSON.stringify(form),
    specifications: JSON.stringify(specifications),
})

export function useRepairRequestFormData({
    isEdit,
    repairRequest,
    isLoadingPage,
    pageLoadError,
    form,
    specifications,
    setForm,
    setSpecifications,
    normalizeSpecifications,
}) {
    // Hydrate each repair request only once. Refetches must not overwrite edits.
    const initializedRequestIdRef = useRef(null)
    const [initialSnapshot, setInitialSnapshot] = useState(null)
    const currentSnapshot = takeSnapshot(form, specifications)

    useEffect(() => {
        if (!isEdit || !repairRequest) {
            return
        }

        const requestId = String(repairRequest.id)
        if (initializedRequestIdRef.current === requestId) {
            return
        }

        const mappedForm = {
            ...createEmptyRequestForm(),

            id: repairRequest.id,
            request_date: repairRequest.request_date ?? '',
            closing_date: repairRequest.closing_date ?? '',
            request_number: repairRequest.request_number ?? '',
            status: repairRequest.status ?? 'open',
            location: repairRequest.location ?? 'site',
            logistics_type: repairRequest.location === 'site' ? repairRequest.logistics_type ?? null : null,
            repair_company: getRepairRelationId(repairRequest.repair_company) ?? '',
            customerId: getRepairRelationId(repairRequest.construction_object?.customer) ?? '',
            construction_object: getRepairRelationId(repairRequest.construction_object) ?? '',
            rental_contract: getRepairRelationId(repairRequest.rental_contract) ?? '',
            is_after_return: Boolean(repairRequest.is_after_return),
            description: repairRequest.description ?? '',
            inspection_description: repairRequest.inspection_description ?? '',
            closing_description: repairRequest.closing_description ?? '',
        }

        const mappedSpecifications = normalizeSpecifications(repairRequest.specifications ?? [])

        // A new request gets its own initial snapshot. A background refresh
        // of the same request must preserve its form, specifications and dirty state.
        initializedRequestIdRef.current = requestId
        setForm(mappedForm)
        setSpecifications(mappedSpecifications)

        setInitialSnapshot(takeSnapshot(mappedForm, mappedSpecifications))
    }, [isEdit, repairRequest, normalizeSpecifications, setForm, setSpecifications])

    useEffect(() => {
        if (isEdit || isLoadingPage || pageLoadError || initialSnapshot !== null) {
            return
        }

        setInitialSnapshot(takeSnapshot(form, specifications))
    }, [isEdit, isLoadingPage, pageLoadError, initialSnapshot, form, specifications])

    const specificationsChanged = Boolean(
        initialSnapshot && currentSnapshot.specifications !== initialSnapshot.specifications,
    )

    return {
        isDirty: Boolean(initialSnapshot && (currentSnapshot.form !== initialSnapshot.form || specificationsChanged)),
        specificationsChanged,
        markClean: () => setInitialSnapshot(currentSnapshot),
    }
}
