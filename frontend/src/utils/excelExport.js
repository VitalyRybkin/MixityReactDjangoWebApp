import ExcelJS from 'exceljs'
import { saveAs } from 'file-saver'

const excelFileType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

export const excelThinBorder = {
    top: { style: 'thin' },
    left: { style: 'thin' },
    bottom: { style: 'thin' },
    right: { style: 'thin' },
}

// Only filename components are sanitized; worksheet cell values retain original text.
// Covers forbidden path characters on Windows/macOS/Linux and ASCII controls.
export function sanitizeFilenamePart(value) {
    const forbidden = '/\\:*?"<>|'
    const safe = Array.from(String(value ?? ''))
        .map((char) => {
            const code = char.codePointAt(0)
            return code < 32 || code === 127 || forbidden.includes(char) ? '_' : char
        })
        .join('')
        .replace(/\s+/g, ' ')
        .trim()
        .replace(/[. ]+$/g, '')

    return Array.from(safe).slice(0, 100).join('') || 'unknown'
}

export function requireExcelRows(data) {
    const rows = Array.isArray(data) ? data : data?.results
    if (!Array.isArray(rows) || !rows.length) {
        throw new Error('NO_DATA')
    }
    return rows
}

export function formatFilteringDate(dateStr, includeYear = false) {
    if (!dateStr) return ''
    const [year, month, day] = dateStr.split('-')
    return includeYear ? `${day}.${month}.${year}` : `${day}.${month}`
}

export function formatExcelDatePeriod({ dateFrom, dateTo } = {}) {
    if (!dateFrom || !dateTo || dateFrom === dateTo) {
        return formatFilteringDate(dateFrom || dateTo, true)
    }
    return `${formatFilteringDate(dateFrom)}-${formatFilteringDate(dateTo, true)}`
}

export function excelColumnWidth(key, rows, { min = 0, max = Infinity, padding = 3 } = {}) {
    let longest = key.length
    for (const row of rows) {
        longest = Math.max(longest, String(row[key] ?? '').length)
    }
    return Math.min(max, Math.max(min, longest + padding))
}

export function createExcelWorksheet(name, columns, rows) {
    const workbook = new ExcelJS.Workbook()
    const worksheet = workbook.addWorksheet(name)
    worksheet.columns = columns
    worksheet.addRows(rows)
    return { workbook, worksheet }
}

export function styleExcelHeader(worksheet, { wrapText = false } = {}) {
    const alignment = { horizontal: 'center', vertical: 'middle' }
    if (wrapText) alignment.wrapText = true

    worksheet.getRow(1).eachCell((cell) => {
        cell.font = { bold: true, color: { argb: 'FF000000' } }
        cell.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFF5EFEB' } }
        cell.alignment = alignment
    })
}

export async function prepareExcelFile(workbook, filename) {
    const buffer = await workbook.xlsx.writeBuffer()
    return { filename, blob: new Blob([buffer], { type: excelFileType }) }
}

export function downloadExcelFile({ blob, filename }) {
    saveAs(blob, filename)
}
