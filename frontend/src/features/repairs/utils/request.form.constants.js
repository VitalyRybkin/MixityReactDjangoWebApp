const localISODate = () => {
    const date = new Date()
    const year = date.getFullYear()
    const month = String(date.getMonth() + 1).padStart(2, '0')
    const day = String(date.getDate()).padStart(2, '0')
    return `${year}-${month}-${day}`
}

// Recompute defaults when a new form is mounted, not when the app's JS loads.
export const createEmptyRequestForm = () => ({
    request_date: localISODate(),
    closing_date: '',
    status: 'open',
    location: 'site',
    logistics_type: null,
    customerId: '',
    construction_object: '',
    // null: suggest an active contract; '': explicitly no contract (legacy edit).
    rental_contract: null,
    is_after_return: false,
    description: '',
    closing_description: '',
})

export const statusOptions = {
    open: 'Открыта',
    closed: 'Закрыта',
}

export const locationOptions = {
    site: 'На объекте',
    workshop: 'В мастерской',
}

// Eligibility is independent of request type: delivery and pickup can be rebillable.
// Permissions and has_rebillable_items are checked by the list component.
export const isRepairAgreementEligible = (request) => request != null
