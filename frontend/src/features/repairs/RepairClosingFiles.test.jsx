import { Blob as NodeBlob } from 'node:buffer'

import { act } from 'react'
import { createRoot } from 'react-dom/client'

import { AxiosError } from 'axios'
import { saveAs } from 'file-saver'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import api, { startAuthSession } from '../../api.js'
import { viewUpd } from '../orders/utils/orders.queries.js'

import RepairFilesSection from './components/RepairFilesSection.jsx'
import { uploadClosingFile } from './utils/repair.files.queries.js'
import { viewClosingFile } from './utils/viewClosingFile.js'

vi.mock('file-saver', () => ({ saveAs: vi.fn() }))

const requestId = 42
const file = { id: 8, file: '/media/repair_closing/legacy.pdf', file_name: 'Акт закрытия' }
const contents = '/api/repair/requests/42/closing_files/8/content/'
const originalAdapter = api.defaults.adapter
const originalBlob = globalThis.Blob
const originalCreateObjectURL = URL.createObjectURL
const originalRevokeObjectURL = URL.revokeObjectURL
let adapter
let tab
let root
let container
let showSnackbar

const response = (config, data, headers = {}) => ({ config, data, headers, status: 200 })
const failure = (config, status, message) => new AxiosError(
    message,
    AxiosError.ERR_BAD_REQUEST,
    config,
    null,
    {
        ...response(config, new Blob([JSON.stringify({ errors: { detail: message } })], {
            type: 'application/json',
        })),
        status,
    },
)

beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    globalThis.Blob = NodeBlob
    startAuthSession('existing-access', 'existing-refresh')
    adapter = vi.fn()
    api.defaults.adapter = adapter
    tab = {
        closed: false,
        opener: window,
        document: { title: '', body: { textContent: '' } },
        location: { replace: vi.fn() },
        close: vi.fn(() => { tab.closed = true }),
    }
    vi.spyOn(window, 'open').mockReturnValue(tab)
    URL.createObjectURL = vi.fn(() => 'blob:closing-file')
    URL.revokeObjectURL = vi.fn()
    vi.mocked(saveAs).mockReset()
    showSnackbar = vi.fn()
})

afterEach(async () => {
    if (root) await act(async () => root.unmount())
    container?.remove()
    root = undefined
    container = undefined
    vi.useRealTimers()
    vi.restoreAllMocks()
    api.defaults.adapter = originalAdapter
    globalThis.Blob = originalBlob
    URL.createObjectURL = originalCreateObjectURL
    URL.revokeObjectURL = originalRevokeObjectURL
    localStorage.clear()
})

describe('authenticated closing files', () => {
    it('sends multipart uploads with the existing display name and bearer token', async () => {
        const pdf = new File(['%PDF-'], 'original.pdf', { type: 'application/pdf' })
        adapter.mockImplementation(async (config) => response(config, { id: file.id }))

        await expect(uploadClosingFile({ requestId, file: pdf, fileName: file.file_name }))
            .resolves.toEqual({ id: file.id })

        expect(adapter).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            method: 'post',
            url: '/api/repair/requests/42/closing_files/',
            headers: expect.objectContaining({ Authorization: 'Bearer existing-access' }),
        }))
        const body = adapter.mock.calls[0][0].data
        expect(body).toBeInstanceOf(FormData)
        expect(body.get('file').name).toBe('original.pdf')
        expect(body.get('file_name')).toBe(file.file_name)
    })

    it('previews a PDF after refreshing a token and revokes the Blob URL', async () => {
        const pdf = new Blob(['%PDF-'], { type: 'application/pdf' })
        const sent = []
        const record = (config) => sent.push([config.url, config.headers.Authorization])
        adapter.mockImplementationOnce(async (config) => {
            record(config)
            throw failure(config, 401, 'Истёк токен')
        }).mockImplementationOnce(async (config) => {
            record(config)
            return response(config, { access: 'refreshed-access' })
        }).mockImplementationOnce(async (config) => {
            record(config)
            return response(config, pdf, { 'content-type': 'application/pdf' })
        })

        await viewClosingFile(requestId, file, showSnackbar)

        expect(sent).toEqual([
            [contents, 'Bearer existing-access'],
            ['/api/auth/token/refresh/', undefined],
            [contents, 'Bearer refreshed-access'],
        ])
        expect(tab.opener).toBeNull()
        expect(tab.document.title).toBe(file.file_name)
        expect(URL.createObjectURL).toHaveBeenCalledExactlyOnceWith(pdf)
        expect(tab.location.replace).toHaveBeenCalledExactlyOnceWith('blob:closing-file')
        expect(saveAs).not.toHaveBeenCalled()
        expect(showSnackbar).not.toHaveBeenCalled()
        await vi.advanceTimersByTimeAsync(60_000)
        expect(URL.revokeObjectURL).toHaveBeenCalledExactlyOnceWith('blob:closing-file')
    })

    it.each([
        ['application/octet-stream', "attachment; filename*=UTF-8''%D0%90%D0%BA%D1%82.docx", 'Акт.docx'],
        ['text/html', 'attachment; filename="old.html"', 'old.html'],
        ['application/pdf', 'attachment; filename="download.pdf"', 'download.pdf'],
    ])('downloads %s with disposition %s instead of navigating a tab', async (type, disposition, expected) => {
        adapter.mockImplementation(async (config) => response(config, new Blob(['legacy'], { type }), {
            'content-disposition': disposition,
        }))

        await viewClosingFile(requestId, file, showSnackbar)

        expect(adapter.mock.calls[0][0].url).toBe(contents)
        expect(tab.close).toHaveBeenCalledOnce()
        expect(tab.location.replace).not.toHaveBeenCalled()
        expect(URL.createObjectURL).not.toHaveBeenCalled()
        expect(saveAs).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
            type: 'application/octet-stream',
        }), expected)
    })

    it.each([undefined, 'inline; filename="error.html"', 'attachment-preview; filename="error.html"'])(
        'rejects an unexpected HTML success response with disposition %s',
        async (disposition) => {
            const html = new Blob(['<html>Unexpected response</html>'], { type: 'text/html' })
            adapter.mockImplementation(async (config) => response(
                config, html, disposition ? { 'content-disposition': disposition } : {},
            ))

            await viewClosingFile(requestId, file, showSnackbar)

            expect(tab.close).toHaveBeenCalledOnce()
            expect(tab.location.replace).not.toHaveBeenCalled()
            expect(URL.createObjectURL).not.toHaveBeenCalled()
            expect(saveAs).not.toHaveBeenCalled()
            expect(showSnackbar).toHaveBeenCalledExactlyOnceWith('Сервер не вернул файл закрытия.', 'error')
        },
    )

    it('previews legacy JPEG content by trusted response type', async () => {
        const jpeg = new Blob(['photo'], { type: 'image/jpeg' })
        adapter.mockImplementation(async (config) => response(config, jpeg))

        await viewClosingFile(requestId, file, showSnackbar)

        expect(URL.createObjectURL).toHaveBeenCalledExactlyOnceWith(jpeg)
        expect(tab.location.replace).toHaveBeenCalledExactlyOnceWith('blob:closing-file')
        expect(saveAs).not.toHaveBeenCalled()
    })

    it.each([
        [400, 'Запрос не принят', 'Запрос не принят'],
        [401, 'Не удалось обновить токен', 'Войдите в систему, чтобы открыть файл.'],
        [403, 'Недостаточно прав', 'Недостаточно прав'],
        [404, 'Файл не найден', 'Файл не найден'],
    ])('closes the reserved tab and reports a %s response', async (status, message, expected) => {
        adapter.mockImplementation(async (config) => { throw failure(config, status, message) })

        await viewClosingFile(requestId, file, showSnackbar)

        expect(tab.close).toHaveBeenCalledOnce()
        expect(tab.location.replace).not.toHaveBeenCalled()
        expect(saveAs).not.toHaveBeenCalled()
        expect(showSnackbar).toHaveBeenCalledExactlyOnceWith(expected, 'error')
    })

    it('renders closing files as actions and keeps initial attachment links as before', async () => {
        container = document.createElement('div')
        document.body.appendChild(container)
        root = createRoot(container)
        adapter.mockImplementation(async (config) => response(config, new Blob(['%PDF-'], {
            type: 'application/pdf',
        })))
        const sectionProps = { onUpload: vi.fn(), onDelete: vi.fn() }
        await act(async () => root.render(
            <>
                <RepairFilesSection
                    title="Файлы закрытия"
                    files={[file]}
                    onView={(item) => viewClosingFile(requestId, item, showSnackbar)}
                    {...sectionProps}
                />
                <RepairFilesSection
                    title="Файлы заявки"
                    files={[{ id: 9, file: '/media/repair_request/initial.jpg', file_name: 'Фото заявки' }]}
                    {...sectionProps}
                />
            </>,
        ))

        expect([...container.querySelectorAll('a[href]')].map((link) => link.getAttribute('href')))
            .toEqual(['/media/repair_request/initial.jpg', '/media/repair_request/initial.jpg'])
        const label = [...container.querySelectorAll('button')].find((item) => item.textContent === file.file_name)
        await act(async () => label.click())
        expect(adapter.mock.calls[0][0].url).toBe(contents)
        expect(tab.location.replace).toHaveBeenCalledExactlyOnceWith('blob:closing-file')
    })
})

it('keeps UPD on the authenticated endpoint and rejects unexpected preview types', async () => {
    adapter.mockImplementation(async (config) => response(config, new Blob(['response'], { type: 'text/html' })))

    await expect(viewUpd(requestId)).rejects.toThrow('Сервер не вернул файл УПД.')
    expect(adapter).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
        url: '/api/orders/42/upd/',
        responseType: 'blob',
        headers: expect.objectContaining({ Authorization: 'Bearer existing-access' }),
    }))
})

it('preserves an authorized legacy UPD attachment response', async () => {
    const blob = new Blob(['legacy content'], { type: 'application/octet-stream' })
    const disposition = 'attachment; filename="old-upd.doc"'
    adapter.mockImplementation(async (config) => response(config, blob, { 'content-disposition': disposition }))

    await expect(viewUpd(requestId)).resolves.toEqual({
        blob,
        mediaType: 'application/octet-stream',
        disposition,
    })
})
