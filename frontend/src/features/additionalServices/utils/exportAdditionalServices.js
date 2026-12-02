import {
    createExcelWorksheet,
    downloadExcelFile,
    excelThinBorder,
    formatExcelDatePeriod,
    prepareExcelFile,
    requireExcelRows,
    sanitizeFilenamePart,
    styleExcelHeader,
} from '../../../utils/excelExport.js'
import { DIRECTIONS, STATUSES } from './additionalServices.constants.js'

const dateStyle = { numFmt: 'dd.mm.yyyy' }
const amountStyle = { numFmt: '#,##0.00' }

const columns = [
    { header: '№ заявки', key: 'id', width: 12 },
    { header: 'Дата услуги', key: 'service_date', width: 16, style: dateStyle },
    { header: 'Дата закрытия', key: 'closing_date', width: 18, style: dateStyle },
    { header: 'Направление', key: 'direction', width: 28 },
    { header: 'Статус', key: 'status', width: 14 },
    { header: 'Контрагент', key: 'customer', width: 28 },
    { header: 'Объект', key: 'construction_object', width: 28 },
    { header: 'Адрес объекта', key: 'construction_object_address', width: 36 },
    { header: 'Исполнитель', key: 'provider', width: 30 },
    { header: 'Сумма услуг, ₽', key: 'additional_service_sum', width: 22, style: amountStyle },
    { header: 'К перевыставлению, ₽', key: 'additional_service_rebill_sum', width: 24, style: amountStyle },
]

const excelDate = (value) => (value ? new Date(`${value}T00:00:00Z`) : null)

const excelAmount = (value) => {
    if (value == null) return null

    const amount = Number(value)
    // Keep cents intact when the amount exceeds Excel's numeric precision.
    return Math.abs(amount) < 1e13 ? amount : String(value)
}

export async function exportAdditionalServicesToExcel(rows, filters = {}) {
    const excelRows = requireExcelRows(rows).map((row) => ({
        ...row,
        service_date: excelDate(row.service_date),
        closing_date: excelDate(row.closing_date),
        direction: DIRECTIONS[row.direction] ?? row.direction,
        status: STATUSES[row.status] ?? row.status,
        provider: row.carrier ?? row.repair_company,
        additional_service_sum: excelAmount(row.additional_service_sum),
        additional_service_rebill_sum: excelAmount(row.additional_service_rebill_sum),
    }))
    const { workbook, worksheet } = createExcelWorksheet('Дополнительные услуги', columns, excelRows)

    styleExcelHeader(worksheet, { wrapText: true })
    worksheet.eachRow((row) => {
        row.eachCell({ includeEmpty: true }, (cell) => {
            cell.border = excelThinBorder
        })
    })
    worksheet.views = [{ state: 'frozen', ySplit: 1 }]
    worksheet.autoFilter = {
        from: { row: 1, column: 1 },
        to: { row: 1, column: columns.length },
    }

    const period = formatExcelDatePeriod(filters)
    const filename = `дополнительные_услуги${period ? `_${sanitizeFilenamePart(period)}` : ''}.xlsx`
    downloadExcelFile(await prepareExcelFile(workbook, filename))
}
