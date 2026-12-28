import { act } from 'react'
import { expect, it, vi } from 'vitest'

import { loadDocumentSeal } from '../../utils/documentSeal.js'
import { preparePowerOfAttorneyFile } from './exportPowerOfAttorney.jsx'

const { html2pdf } = vi.hoisted(() => ({ html2pdf: vi.fn() }))
vi.mock('html2pdf.js', () => ({ default: html2pdf }))
vi.mock('../../utils/documentSeal.js', () => ({ loadDocumentSeal: vi.fn() }))

it('prints the new manager and seal for the exported order', async () => {
    const src = 'data:image/png;base64,AA=='
    loadDocumentSeal.mockResolvedValueOnce(src)
    const worker = {
        set: () => worker,
        from: vi.fn(() => worker),
        toPdf: () => worker,
        get: async () => ({ output: () => new Blob(['pdf']) }),
    }
    html2pdf.mockReturnValue(worker)
    await act(() => preparePowerOfAttorneyFile({ id: 27 }))
    expect(loadDocumentSeal).toHaveBeenCalledWith('powers-of-attorney', 27)
    const [[page]] = worker.from.mock.calls
    for (const label of ['Покупатель', 'Организация', 'Плательщик']) {
        expect(page.textContent).toContain(`${label}: ООО "А.С.П. ОСНОВА"`)
    }
    expect(page.textContent).toContain('195213, г. Санкт-Петербург, пр. Шаумяна, д.46, пом. 61')
    expect(page.querySelector('.poa-manager-block').textContent).toContain('Мишенькин Е. А.')
    expect(page.querySelector('.poa-stamp img').getAttribute('src')).toBe(src)
})
