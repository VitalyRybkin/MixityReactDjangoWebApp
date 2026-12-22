export const customerApiPaths = {
    listCreate: () => '/api/orders/customers/',
    detail: (id) => `/api/orders/customers/${id}/`,
    contacts: (id) => `/api/orders/customers/${id}/contacts/`,
}

export const constructionObjectsApiPaths = {
    prices: (objectId) => `/api/orders/construction_objects/${objectId}/prices/`,
    listCreate: (id) => `/api/orders/customers/${id}/construction_objects/`,
    detail: (id, objectId) => `/api/orders/customers/${id}/construction_objects/${objectId}/`,
}

export const rentalContractsApiPaths = {
    listCreate: (customerId) => `${customerApiPaths.detail(customerId)}rental_contracts/`,
    detail: (customerId, contractId) => `${customerApiPaths.detail(customerId)}rental_contracts/${contractId}/`,
}
