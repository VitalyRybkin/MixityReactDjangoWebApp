import {
    createExcelWorksheet,
    downloadExcelFile,
    excelColumnWidth,
    excelThinBorder,
    formatFilteringDate,
    prepareExcelFile,
    requireExcelRows,
    styleExcelHeader,
} from '../../../utils/excelExport.js'

import { getRepairScenarioLabel } from './repair.request.presentation.js'
import { locationOptions, statusOptions } from './request.form.constants.js'

export { formatFilteringDate }

const excelAmount = (value) => {
    if (value == null) return null

    const amount = Number(value)
    // Excel retains fifteen significant digits in numeric cells.
    return Math.abs(amount) < 1e13 ? amount : String(value)
}

export async function exportRequestsToExcel(requests, filters = {}) {
    const jsonData = requireExcelRows(requests)

    const rows = jsonData.map((request) => ({
        'Номер': request.id ?? '',
        'Дата заявки': formatFilteringDate(request.request_date, true),
        'Дата закрытия': formatFilteringDate(request.closing_date, true),
        'Заказчик': request.customer ?? '',
        'Объект': request.construction_object ?? '',
        'Адрес объекта': request.construction_object_address ?? '',
        'Ремонтирующая организация': request.repair_company ?? '',
        'Сумма заявки': excelAmount(request.request_sum),
        'Перевыставлено': excelAmount(request.rebillable_sum),
        'Статус': statusOptions[request.status] ?? request.status ?? '',
        'Место ремонта': locationOptions[request.location] ?? request.location ?? '',
        'Вид заявки': getRepairScenarioLabel(request),
        'Запрос на ремонт': request.description ?? '',
        'Результат выезда': request.inspection_description ?? '',
        'Закрытие заявки': request.closing_description ?? '',
    }))

    const columns = [
        'Номер',
        'Дата заявки',
        'Дата закрытия',
        'Заказчик',
        'Объект',
        'Адрес объекта',
        'Ремонтирующая организация',
        'Сумма заявки',
        'Перевыставлено',
        'Статус',
        'Место ремонта',
        'Вид заявки',
        'Запрос на ремонт',
        'Результат выезда',
        'Закрытие заявки',
    ]

    const columnDefinitions = columns.map((key) => ({
        header: key,
        key,
        width: excelColumnWidth(key, rows, { min: 14, max: 50 }),
    }))
    const { workbook, worksheet } = createExcelWorksheet('Заявки на ремонт', columnDefinitions, rows)

    worksheet.getColumn('Адрес объекта').width = 35

    worksheet.getColumn('Сумма заявки').width = 18
    worksheet.getColumn('Сумма заявки').numFmt = '#,##0.00'
    worksheet.getColumn('Перевыставлено').width = 18
    worksheet.getColumn('Перевыставлено').numFmt = '#,##0.00'

    styleExcelHeader(worksheet, { wrapText: true })

    worksheet.eachRow((row, rowNumber) => {
        row.eachCell({ includeEmpty: true }, (cell) => {
            cell.border = excelThinBorder

            if (rowNumber > 1) {
                cell.alignment = {
                    horizontal: 'left',
                    vertical: 'top',
                    wrapText: true,
                }
            }
        })
    })

    worksheet.views = [
        { state: 'frozen', ySplit: 1 },
    ]

    worksheet.autoFilter = {
        from: { row: 1, column: 1 },
        to: { row: 1, column: columns.length },
    }

    const startPeriod = formatFilteringDate(filters.dateFrom)
    const endPeriod = formatFilteringDate(filters.dateTo, true)

    const period = filters.dateFrom && filters.dateTo
        ? filters.dateFrom === filters.dateTo
            ? endPeriod
            : `${startPeriod}-${endPeriod}`
        : formatFilteringDate(
            filters.dateFrom ?? filters.dateTo,
            true,
        )

    const filename = `заявки_на_ремонт${period ? `_${period}` : ''}.xlsx`

    downloadExcelFile(await prepareExcelFile(workbook, filename))
}
