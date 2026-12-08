import { Blob as NodeBlob, Buffer } from 'node:buffer'

import ExcelJS from 'exceljs'
import { saveAs } from 'file-saver'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { exportRequestsToExcel } from '../features/repairs/utils/exportRequests.js'
import { exportOrdersToExcel, prepareOrdersExcelFile } from '../pages/utils/exportOrders.js'

import { formatExcelDatePeriod, requireExcelRows, sanitizeFilenamePart } from './excelExport.js'

vi.mock('file-saver', () => ({ saveAs: vi.fn() }))

async function readWorkbook(blob) {
    const workbook = new ExcelJS.Workbook()
    await workbook.xlsx.load(Buffer.from(await blob.arrayBuffer()))
    return workbook
}

describe('Excel export utilities', () => {
    beforeEach(() => {
        vi.clearAllMocks()
        vi.stubGlobal('Blob', NodeBlob)
    })

    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('requires rows and accepts the API list envelope', () => {
        const rows = [{ id: 1 }]
        expect(requireExcelRows(rows)).toBe(rows)
        expect(requireExcelRows({ results: rows })).toBe(rows)
        expect(() => requireExcelRows({ results: [] })).toThrow('NO_DATA')
        expect(() => requireExcelRows({ results: 'invalid' })).toThrow('NO_DATA')
    })

    it('sanitizes a filename component and falls back for empty values', () => {
        expect(sanitizeFilenamePart('  Склад/Север:*?.  ')).toBe('Склад_Север___')
        expect(sanitizeFilenamePart('...')).toBe('unknown')
        expect(sanitizeFilenamePart('😃'.repeat(101))).toBe('😃'.repeat(100))
    })

    it('formats complete, open-ended, and empty date periods', () => {
        expect(formatExcelDatePeriod()).toBe('')
        expect(formatExcelDatePeriod({ dateFrom: '', dateTo: '2026-11-02' })).toBe('02.11.2026')
        expect(formatExcelDatePeriod({ dateFrom: '2026-11-01' })).toBe('01.11.2026')
        expect(formatExcelDatePeriod({ dateFrom: '2026-11-01', dateTo: '2026-11-01' })).toBe('01.11.2026')
        expect(formatExcelDatePeriod({ dateFrom: '2026-11-01', dateTo: '2026-11-02' })).toBe('01.11-02.11.2026')
    })

    it('preserves order merges, quantity alignment, and the download filename', async () => {
        const orders = {
            results: [
                {
                    id: 42,
                    delivery_date: '2026-11-01',
                    products: [
                        { product: { name: 'Шпаклёвка' }, piece_based_quantity: 3 },
                        { product: { name: 'Краска' }, weight_quantity: 2 },
                    ],
                },
                { id: 43 },
            ],
        }
        const filters = { dateFrom: '2026-11-01', dateTo: '2026-11-02', warehouseId: 1 }
        const warehouses = [{ id: 1, name: 'Склад/Север' }]
        const file = await prepareOrdersExcelFile(orders, filters, warehouses)

        expect(saveAs).not.toHaveBeenCalled()
        expect(file.filename).toBe('заявки_склад_Склад_Север_01.11-02.11.2026.xlsx')
        expect(file.blob.type).toBe('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        const sheet = (await readWorkbook(file.blob)).getWorksheet('Заявки')
        expect(sheet.getCell('A3').master.address).toBe('A2')
        expect(sheet.getCell('F2').value).toBe(3)
        expect(sheet.getCell('F2').alignment.horizontal).toBe('right')
        expect(sheet.getCell('E4').fill.fgColor.argb).toBe('FFFFE5E5')

        await exportOrdersToExcel(orders, filters, warehouses)
        expect(saveAs).toHaveBeenCalledWith(expect.any(Blob), file.filename)
    })

    it('preserves repair amounts, date text, and worksheet styling', async () => {
        await exportRequestsToExcel([{
            request_date: '2026-11-01',
            request_sum: '12.30',
            rebillable_sum: '4.50',
        }], {
            dateTo: '2026-11-02',
        })

        const [blob, filename] = saveAs.mock.calls[0]
        expect(filename).toBe('заявки_на_ремонт_02.11.2026.xlsx')
        const sheet = (await readWorkbook(blob)).getWorksheet('Заявки на ремонт')
        expect(sheet.getCell('B2').value).toBe('01.11.2026')
        expect(sheet.getCell('H2').value).toBe(12.3)
        expect(sheet.getCell('H2').numFmt).toBe('#,##0.00')
        expect(sheet.getCell('H1').value).toBe('Сумма заявки')
        expect(sheet.getCell('I1').value).toBe('Перевыставлено')
        expect(sheet.getCell('I2').value).toBe(4.5)
        expect(sheet.getCell('I2').numFmt).toBe('#,##0.00')
        expect(sheet.getCell('A1').alignment.wrapText).toBe(true)
        expect(sheet.getCell('A2').border.top.style).toBe('thin')
        expect(sheet.getColumn(6).width).toBe(35)
        expect(sheet.views[0]).toMatchObject({ state: 'frozen', ySplit: 1 })
    })

    it('keeps the backend row order and exports repair and logistics scenarios separately from the location', async () => {
        await exportRequestsToExcel([
            { id: 8, request_date: '2026-11-04', location: 'site', logistics_type: 'pickup' },
            { id: 5, request_date: '2026-11-03', location: 'workshop', logistics_type: null },
            { id: 9, request_date: '2026-11-02', location: 'site', logistics_type: 'delivery' },
            { id: 3, request_date: '2026-11-01', location: 'site', logistics_type: null },
            {
                id: 7, request_date: '2026-11-01', location: 'site', logistics_type: 'replacement',
                request_sum: '300.00', rebillable_sum: '90071992547409925.01',
            },
        ])

        const [blob] = saveAs.mock.calls[0]
        const sheet = (await readWorkbook(blob)).getWorksheet('Заявки на ремонт')
        expect(sheet.getColumn('A').values.slice(2)).toEqual([8, 5, 9, 3, 7])
        expect(sheet.getColumn('K').values.slice(1)).toEqual([
            'Место ремонта', 'На объекте', 'В мастерской', 'На объекте', 'На объекте', 'На объекте',
        ])
        expect(sheet.getColumn('L').values.slice(1)).toEqual([
            'Вид заявки', 'Вывоз', 'Ремонт в мастерской', 'Доставка', 'Ремонт на объекте', 'Замена',
        ])
        expect(sheet.getCell('H6').value).toBe(300)
        expect(sheet.getCell('I6').value).toBe('90071992547409925.01')
    })
})
