import { Blob as NodeBlob, Buffer } from 'node:buffer'

import ExcelJS from 'exceljs'
import { saveAs } from 'file-saver'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { exportAdditionalServicesToExcel } from './exportAdditionalServices.js'

vi.mock('file-saver', () => ({ saveAs: vi.fn() }))

const HEADERS = [
    '№ заявки',
    'Дата услуги',
    'Дата закрытия',
    'Направление',
    'Статус',
    'Контрагент',
    'Объект',
    'Адрес объекта',
    'Исполнитель',
    'Сумма услуг, ₽',
    'К перевыставлению, ₽',
]

async function getDownloadedWorksheet() {
    expect(saveAs).toHaveBeenCalledTimes(1)
    const [blob, filename] = vi.mocked(saveAs).mock.calls[0]
    expect(blob).toBeInstanceOf(NodeBlob)
    expect(blob.type).toBe('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    const workbook = new ExcelJS.Workbook()
    await workbook.xlsx.load(Buffer.from(await blob.arrayBuffer()))
    const worksheet = workbook.getWorksheet('Дополнительные услуги')
    expect(worksheet).toBeDefined()
    return { worksheet, filename }
}

describe('Additional Services Excel workbook', () => {
    beforeEach(() => {
        vi.clearAllMocks()
        vi.stubGlobal('Blob', NodeBlob)
    })

    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('saves a real XLSX with the agreed columns, values, dates and formatting', async () => {
        const rows = [
            {
                id: 52,
                service_date: '2026-11-18',
                closing_date: '2026-11-20',
                direction: 'delivery',
                status: 'closed',
                customer: 'ООО Миксити',
                carrier: 'Транспорт Север',
                repair_company: null,
                construction_object: 'Объект А',
                construction_object_address: 'Санкт-Петербург, Невский проспект',
                additional_service_sum: '1234.56',
                additional_service_rebill_sum: '1200.00',
            },
            {
                id: 51,
                service_date: '2026-11-19',
                closing_date: null,
                direction: 'site_work',
                status: 'open',
                customer: 'ООО Заказчик',
                carrier: null,
                repair_company: 'Ремонтная компания',
                construction_object: 'Объект Б',
                construction_object_address: '',
                additional_service_sum: '10000000000000.01',
                additional_service_rebill_sum: '123456789012345.67',
            },
        ]
        const originalRows = structuredClone(rows)
        const filters = { dateFrom: '2026-11-18', dateTo: '2026-11-20' }
        const originalFilters = structuredClone(filters)

        await exportAdditionalServicesToExcel(rows, filters)
        const { worksheet, filename } = await getDownloadedWorksheet()

        expect(filename).toBe('дополнительные_услуги_18.11-20.11.2026.xlsx')
        expect(worksheet.rowCount).toBe(3)
        expect(worksheet.getRow(1).values.slice(1)).toEqual(HEADERS)

        // The XLSX contains the backend rows in their original order.
        expect(worksheet.getCell('A2').value).toBe(52)
        expect(worksheet.getCell('A3').value).toBe(51)
        expect(worksheet.getCell('D2').value).toBe('Доставка оборудования')
        expect(worksheet.getCell('D3').value).toBe('Работы на объекте')
        expect(worksheet.getCell('E2').value).toBe('Закрыта')
        expect(worksheet.getCell('E3').value).toBe('Открыта')
        expect(worksheet.getCell('F2').value).toBe('ООО Миксити')
        expect(worksheet.getCell('G2').value).toBe('Объект А')
        expect(worksheet.getCell('H2').value).toBe('Санкт-Петербург, Невский проспект')
        expect(worksheet.getCell('I2').value).toBe('Транспорт Север')
        expect(worksheet.getCell('I3').value).toBe('Ремонтная компания')
        expect(['', null]).toContain(worksheet.getCell('H3').value)

        // Dates are actual Excel date cells, with the expected display format.
        for (const [address, date] of [
            ['B2', '2026-11-18'],
            ['C2', '2026-11-20'],
            ['B3', '2026-11-19'],
        ]) {
            const cell = worksheet.getCell(address)
            expect(cell.value).toBeInstanceOf(Date)
            expect(cell.value.toISOString().slice(0, 10)).toBe(date)
            expect(cell.numFmt).toBe('dd.mm.yyyy')
        }
        expect(worksheet.getCell('C3').value).toBeNull()

        // Normal amounts are numeric and retain the established Excel format.
        for (const [address, value] of [['J2', 1234.56], ['K2', 1200]]) {
            const cell = worksheet.getCell(address)
            expect(cell.type).toBe(ExcelJS.ValueType.Number)
            expect(cell.value).toBe(value)
            expect(cell.numFmt).toBe('#,##0.00')
        }

        // High-precision amounts remain exact decimal strings after XLSX round-trip.
        for (const [address, value] of [
            ['J3', '10000000000000.01'],
            ['K3', '123456789012345.67'],
        ]) {
            const cell = worksheet.getCell(address)
            expect(cell.type).toBe(ExcelJS.ValueType.String)
            expect(cell.value).toBe(value)
        }

        expect(worksheet.getCell('A1').font.bold).toBe(true)
        expect(worksheet.getCell('A1').fill.fgColor.argb).toBe('FFF5EFEB')
        expect(worksheet.getCell('A1').alignment.wrapText).toBe(true)
        expect(worksheet.getCell('A2').border.top.style).toBe('thin')
        expect(worksheet.getColumn(11).width).toBe(24)
        expect(worksheet.views[0]).toMatchObject({ state: 'frozen', ySplit: 1 })
        expect(worksheet.autoFilter).toBeTruthy()

        expect(rows).toEqual(originalRows)
        expect(filters).toEqual(originalFilters)
    })

    it('keeps absent optional values blank and supports a filename without a date range', async () => {
        await exportAdditionalServicesToExcel([{
            id: 7,
            service_date: null,
            closing_date: null,
            direction: 'return',
            status: 'open',
            customer: null,
            carrier: null,
            repair_company: null,
            construction_object: null,
            construction_object_address: null,
            additional_service_sum: '0.00',
            additional_service_rebill_sum: null,
        }])

        const { worksheet, filename } = await getDownloadedWorksheet()
        expect(filename).toBe('дополнительные_услуги.xlsx')
        expect(worksheet.getCell('D2').value).toBe('Возврат оборудования')
        for (const address of ['B2', 'C2', 'F2', 'G2', 'H2', 'I2', 'K2']) {
            expect(worksheet.getCell(address).value).toBeNull()
        }
        expect(worksheet.getCell('J2').value).toBe(0)
        expect(worksheet.getCell('J2').numFmt).toBe('#,##0.00')
    })

    it('rejects empty input without creating or downloading a workbook', async () => {
        await expect(exportAdditionalServicesToExcel([])).rejects.toThrow('NO_DATA')
        expect(saveAs).not.toHaveBeenCalled()
    })
})
