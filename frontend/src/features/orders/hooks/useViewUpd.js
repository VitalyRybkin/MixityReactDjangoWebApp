import { useCallback } from 'react'

import { reserveDocumentTab, showProtectedDocument } from '../../../utils/documentResponse.js'

import { viewUpd } from '../utils/orders.queries.js'

export function useViewUpd(showSnackbar) {
    return useCallback(
        async (orderId) => {
            // Reserve the tab during the user's click: after await, browser
            // user activation may expire and window.open can be blocked.
            const previewWindow = reserveDocumentTab('Просмотр УПД', 'Загружаем УПД…')
            if (!previewWindow) {
                showSnackbar('Браузер заблокировал окно просмотра УПД.', 'error')
                return
            }

            try {
                const document = await viewUpd(orderId)
                if (!(document.blob instanceof Blob) || !document.blob.size) {
                    throw new Error('Пустой ответ УПД')
                }
                showProtectedDocument(previewWindow, document, { fallbackName: `upd-${orderId}.pdf` })
            } catch {
                if (!previewWindow.closed) previewWindow.close()
                showSnackbar('Не удалось открыть УПД.', 'error')
            }
        },
        [showSnackbar],
    )
}
