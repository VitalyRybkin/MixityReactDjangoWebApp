import { act } from 'react'

import { afterEach, expect, it, vi } from 'vitest'

import api from '../../../api.js'
import { prepareQualityPassportFiles } from '../../../pages/utils/exportQualityPassports.jsx'
import { loadDocumentSeal } from '../../../utils/documentSeal.js'

import { exportQualityPassport } from './exportQualityPassport.jsx'

const { html2pdf } = vi.hoisted(() => ({ html2pdf: vi.fn() }))
vi.mock('../../../api.js', () => ({ default: { get: vi.fn() } }))
vi.mock('../../../utils/documentSeal.js', () => ({ loadDocumentSeal: vi.fn(async () => 'data:image/png;base64,AA==') }))
vi.mock('html2pdf.js', () => ({ default: html2pdf }))

afterEach(() => {
    vi.restoreAllMocks()
    vi.clearAllMocks()
})

function mockPdf() {
    const blob = new Blob(['pdf'], { type: 'application/pdf' })
    const pdf = { output: vi.fn(() => blob), setProperties: vi.fn() }
    const worker = {
        set: vi.fn(() => worker),
        from: vi.fn(() => worker),
        toPdf: vi.fn(() => worker),
        get: vi.fn(async () => pdf),
    }
    html2pdf.mockReturnValue(worker)

    return { worker, blob }
}

it.each(['28.345', '28.340', '29.000'])(
    'renders batch %s and keeps the numeric passport number in the PDF filename',
    async (batch) => {
        const filename = 'Паспорт_качества_54672_Mixity_02.11.2026.pdf'
        const { worker, blob } = mockPdf()
        const file = await act(() =>
            exportQualityPassport(
                {
                    id: 42,
                    number: 54672,
                    product: { name: 'Mixity' },
                    issue_date: '2026-11-02',
                    batch_number: batch,
                    specifications: [],
                },
                { mode: 'file' },
            ),
        )

        const [[page]] = worker.from.mock.calls
        expect(loadDocumentSeal).toHaveBeenCalledWith('quality-passports', 42)
        expect(page.querySelector('.qp-seal').getAttribute('src')).toBe('data:image/png;base64,AA==')
        expect(page.querySelector('h1').textContent).toBe('ПАСПОРТ КАЧЕСТВА № 54672')
        expect([...page.querySelectorAll('dd')].map((value) => value.textContent)).toContain(batch)
        expect(worker.set).toHaveBeenCalledWith(expect.objectContaining({ filename }))
        expect(file).toEqual({ filename, blob })
    },
)

function passport(id) {
    return {
        id,
        number: id,
        issue_date: '2027-01-01',
        product: { name: 'Mixity' },
        specifications: [
            {
                name: 'Влажность',
                unit_display: '%',
                value: 'Не более 0,5',
                passport_value: '0,40',
                passport_footnote: true,
            },
        ],
        specification_footnote: 'На основании периодических испытаний.',
    }
}

it('uses the same A4 results and footnote for preview and download', async () => {
    const { worker, blob } = mockPdf()
    const previewWindow = { location: {}, close: vi.fn() }
    const write = vi.fn()
    const close = vi.fn()
    const fileHandle = { createWritable: async () => ({ write, close }) }
    const createObjectURL = vi.fn(() => 'blob:preview')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL })
    try {
        await act(() => exportQualityPassport(passport(7), { mode: 'preview', previewWindow }))
        expect(previewWindow.location.href).toBe('blob:preview')
        expect(createObjectURL).toHaveBeenCalledWith(blob)
        window.dispatchEvent(new Event('pagehide'))
        expect(revokeObjectURL).toHaveBeenCalledWith('blob:preview')
        await act(() => exportQualityPassport(passport(7), { fileHandle }))
        expect(write).toHaveBeenCalledWith(blob)
        expect(close).toHaveBeenCalledOnce()
        expect(worker.from).toHaveBeenCalledTimes(2)
        for (const [page] of worker.from.mock.calls) {
            expect([...page.querySelectorAll('tbody td')].map((cell) => cell.textContent)).toEqual([
                '1',
                'Влажность, %*',
                'Не более 0,5',
                '0,40',
            ])
            expect(page.querySelector('.qp-footnote').textContent).toBe('* На основании периодических испытаний.')
        }
        expect(worker.set).toHaveBeenCalledWith(
            expect.objectContaining({
                jsPDF: { format: 'a4', unit: 'mm', orientation: 'portrait' },
            }),
        )
    } finally {
        vi.unstubAllGlobals()
    }
})

it('exports each assigned historical passport once and uses compact spacing on tall pages', async () => {
    const { worker, blob } = mockPdf()
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ width: 794, height: 1250 })
    api.get.mockResolvedValueOnce({ data: passport(8) }).mockResolvedValueOnce({ data: passport(3) })
    const files = await act(() =>
        prepareQualityPassportFiles([
            { order_items: [{ quality_passport: 8 }, { quality_passport: { id: 3 } }] },
            { order_products: [{ quality_passport: 8 }, { quality_passport: null }] },
        ]),
    )
    expect(api.get.mock.calls).toEqual([['/api/catalog/quality-passports/8/'], ['/api/catalog/quality-passports/3/']])
    expect(files).toEqual([8, 3].map((id) => ({ filename: `Паспорт_качества_${id}_Mixity_01.01.2027.pdf`, blob })))
    expect(worker.from).toHaveBeenCalledTimes(2)
    for (const [page] of worker.from.mock.calls) {
        expect(page.classList.contains('qp-compact')).toBe(true)
        expect(page.querySelector('tbody td:last-child').textContent).toBe('0,40')
    }
})

it('keeps final rows with the note and seal when even the compact passport overflows A4', async () => {
    const { worker } = mockPdf()
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function () {
        if (this.matches('.qp-page')) return { width: 794, height: 1310, top: 0, bottom: 1310 }
        if (this.matches('.qp-specs')) return { top: 300, bottom: 1100 }
        if (this.matches('tbody tr')) return { bottom: 340 + this.sectionRowIndex * 40 }
        return { width: 0, height: 0, top: 0, bottom: 0 }
    })
    const data = passport(15)
    data.specifications = Array.from({ length: 20 }, (_, i) => ({
        ...data.specifications[0],
        name: 'Параметр ' + (i + 1),
        passport_full_width: i === 19,
    }))
    await act(() => exportQualityPassport(data, { mode: 'file' }))
    const [[page]] = worker.from.mock.calls
    const tables = [...page.querySelectorAll('table')]
    expect(tables).toHaveLength(2)
    for (const table of tables) {
        expect(table.tHead.rows[0].cells).toHaveLength(4)
        expect(table.tBodies[0].rows.length).toBeGreaterThan(0)
    }
    expect([...page.querySelectorAll('tbody tr')].map((row) => row.cells[0].textContent)).toEqual(
        data.specifications.map((_, i) => String(i + 1)),
    )
    expect(page.querySelector('.qp-continuation').textContent).toContain('№ 15')
    expect(tables[1].querySelector('td[colspan="3"]').textContent).toContain('Параметр 20')
    expect(page.querySelectorAll('.qp-footnote')).toHaveLength(1)
    expect(page.querySelectorAll('.qp-seal')).toHaveLength(1)
    expect(tables[1].nextElementSibling.className).toBe('qp-footnote')
})
