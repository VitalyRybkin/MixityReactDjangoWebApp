import { expect, it } from 'vitest'

import getErrorMessage from './getErrorMessage.js'

it.each([
    [404, 'No Order matches the given query.', 'Запрашиваемый объект не найден.'],
    [403, 'You do not have permission to perform this action.', 'Недостаточно прав для просмотра объекта.'],
])('shows a readable message for an unavailable notification destination (%i)', (status, detail, message) => {
    const data = { errors: { detail }, messages: ['detail: ' + detail] }
    expect(getErrorMessage({ response: { status, data } })).toBe(message)
})
