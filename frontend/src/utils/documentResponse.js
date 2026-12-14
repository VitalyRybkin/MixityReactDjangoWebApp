import { saveAs } from 'file-saver'

export async function readDocumentResponse(request) {
    let response
    try {
        response = await request
    } catch (error) {
        if (!(error?.response?.data instanceof Blob)) throw error

        const text = await error.response.data.text().catch(() => '')
        let data = text
        try {
            data = JSON.parse(text)
        } catch {
            // Proxies can return text or HTML instead of the API error envelope.
        }
        throw { ...error, response: { ...error.response, data } }
    }

    const { data: blob, headers } = response
    const getHeader = (name) => headers?.get?.(name) ?? headers?.[name.toLowerCase()] ?? headers?.[name]
    return {
        blob,
        mediaType: (getHeader('Content-Type') || blob?.type || '').split(';')[0].trim().toLowerCase(),
        disposition: getHeader('Content-Disposition') ?? '',
    }
}

const safeDownloadName = (name) => {
    const basename = String(name ?? '').split(/[\\/]/).pop()
    const cleaned = [...basename].filter((character) => (
        character.charCodeAt(0) >= 32 && character.charCodeAt(0) !== 127
    )).join('').trim()
    return cleaned && cleaned !== '.' && cleaned !== '..' ? cleaned : null
}

// Django uses filename* for UTF-8 filenames in Content-Disposition.
export function documentDownloadName(disposition, accepts = () => true) {
    const extended = disposition.match(/(?:^|;)\s*filename\*\s*=\s*(?:"([^"]*)"|([^;]*))/i)
    if (extended) {
        const encoded = (extended[1] ?? extended[2] ?? '').trim().match(/^UTF-8'[^']*'(.*)$/i)
        if (encoded) {
            try {
                const name = safeDownloadName(decodeURIComponent(encoded[1]))
                if (name && accepts(name)) return name
            } catch {
                // Use the ordinary filename if the extended value is invalid.
            }
        }
    }
    const regular = disposition.match(/(?:^|;)\s*filename\s*=\s*(?:"([^"]*)"|([^;]*))/i)
    const name = safeDownloadName(regular?.[1] ?? regular?.[2])
    return name && accepts(name) ? name : null
}

export function reserveDocumentTab(title, loadingText) {
    const tab = window.open('', '_blank')
    if (tab) {
        tab.opener = null
        tab.document.title = title
        tab.document.body.textContent = loadingText
    }
    return tab
}

export const isDocumentAttachment = (disposition) => /^attachment(?:\s*;|$)/i.test(disposition.trim())

export function showProtectedDocument(tab, document, {
    previewTypes = ['application/pdf'],
    fallbackName,
    lifetime = 60_000,
}) {
    const { blob, mediaType, disposition } = document
    if (!tab || !previewTypes.includes(mediaType) || isDocumentAttachment(disposition)) {
        if (tab && !tab.closed) tab.close()
        const name = documentDownloadName(disposition) || safeDownloadName(fallbackName) || 'document'
        // Keep legacy formats in the download path even when the saver opens a fallback tab.
        saveAs(blob.slice(0, blob.size, 'application/octet-stream'), name)
        return
    }

    const previewBlob = blob.type === mediaType ? blob : blob.slice(0, blob.size, mediaType)
    const url = URL.createObjectURL(previewBlob)
    if (tab.closed) {
        URL.revokeObjectURL(url)
        return
    }
    try {
        tab.location.replace(url)
    } catch (error) {
        URL.revokeObjectURL(url)
        throw error
    }
    window.setTimeout(() => URL.revokeObjectURL(url), lifetime)
}
