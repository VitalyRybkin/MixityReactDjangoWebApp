export default function getErrorMessage(error) {
    if (error?.isNetworkError) {
        return 'Нет связи с сервером'
    }

    if (error?.response?.data?.detail) {
        return error.response.data.detail
    }

    // A saved link can outlive the resource or the user's permission. The
    // backend wraps these detail errors in a nested validation envelope.
    if (error?.response?.data?.errors?.detail) {
        if (error.response.status === 404) return 'Запрашиваемый объект не найден.'
        if (error.response.status === 403) return 'Недостаточно прав для просмотра объекта.'
    }

    if (error?.response?.data && typeof error.response.data === 'object') {
        const entries = Object.entries(error.response.data)

        if (entries.length) {
            return entries
                .map(([field, messages]) => {
                    const text = Array.isArray(messages) ? messages.join(', ') : String(messages)
                    return `${field}: ${text}`
                })
                .join(' ')
        }
    }

    if (typeof error?.message === 'string' && error.message === 'Network Error') {
        return 'Нет связи с сервером'
    }

    return error?.message || 'Не удалось выполнить запрос'
}
