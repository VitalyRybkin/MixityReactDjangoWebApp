const detailPaths = new Map([
    ['order', '/orders'],
    ['repair', '/repair/requests'],
    ['additional_service', '/additional-services'],
])

export function notificationPath({ entity_type, entity_id }) {
    const path = detailPaths.get(entity_type)
    if (!path || typeof entity_id !== 'string' || !/^[1-9]\d*$/.test(entity_id)) return null
    if (!Number.isSafeInteger(Number(entity_id))) return null
    return `${path}/${entity_id}`
}
