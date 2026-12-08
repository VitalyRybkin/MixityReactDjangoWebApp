import { normalizeDecimal } from './decimal.js'

export function formatRubles(value) {
    const raw = String(value ?? '').trim()
    const isNegative = raw.startsWith('-')
    const amount = normalizeDecimal(isNegative ? raw.slice(1) : raw, Infinity, 2)
    if (amount === null) return '—'

    const [integer, fraction = ''] = amount.split('.')
    const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
    const sign = isNegative && amount !== '0' ? '-' : ''
    return `${sign}${grouped}.${fraction.padEnd(2, '0')} руб.`
}
