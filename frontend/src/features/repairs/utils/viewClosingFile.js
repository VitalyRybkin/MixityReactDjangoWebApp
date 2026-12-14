import { firstError } from '../../../utils/apiError.js'
import { isDocumentAttachment, reserveDocumentTab, showProtectedDocument } from '../../../utils/documentResponse.js'

import { fetchClosingFileContent } from './repair.files.queries.js'

const previewTypes = ['application/pdf', 'image/jpeg']

export async function viewClosingFile(requestId, file, showSnackbar) {
    // Reserve the preview tab while the user's click is still active.
    const tab = reserveDocumentTab(file.file_name || 'Файл закрытия', 'Загрузка файла…')
    try {
        const document = await fetchClosingFileContent(requestId, file.id)
        if (
            !(document.blob instanceof Blob) ||
            !document.blob.size ||
            (!previewTypes.includes(document.mediaType) && !isDocumentAttachment(document.disposition))
        ) {
            showSnackbar('Сервер не вернул файл закрытия.', 'error')
            if (tab && !tab.closed) tab.close()
            return
        }

        showProtectedDocument(tab, document, {
            previewTypes,
            fallbackName: file.file_name || `repair-closing-${file.id}`,
        })
    } catch (error) {
        if (tab && !tab.closed) tab.close()
        const sessionExpired = error?.code === 'AUTH_REFRESH_MISSING' || error?.response?.status === 401
        showSnackbar(
            sessionExpired ? 'Войдите в систему, чтобы открыть файл.' : firstError(error),
            'error',
        )
    }
}
