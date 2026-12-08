export function normalizeDecimal(value, maxWholeDigits, maxDecimalPlaces) {
    const raw = String(value ?? '').trim().replace(',', '.')
    if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw)) return null

    const [whole, fraction = ''] = raw.split('.')
    const integer = whole.replace(/^0+/, '') || '0'
    const decimals = fraction.replace(/0+$/, '')
    if (integer.length > maxWholeDigits || decimals.length > maxDecimalPlaces) return null

    return decimals ? `${integer}.${decimals}` : integer
}

export function parseFixed(value, decimalPlaces) {
    const normalized = normalizeDecimal(value, Infinity, decimalPlaces)
    if (normalized === null) return null

    const [integer, decimals = ''] = normalized.split('.')
    return BigInt(integer + decimals.padEnd(decimalPlaces, '0'))
}

export function formatFixed(units, decimalPlaces) {
    if (decimalPlaces === 0) return String(units)

    const sign = units < 0n ? '-' : ''
    const digits = String(units < 0n ? -units : units).padStart(decimalPlaces + 1, '0')
    return `${sign}${digits.slice(0, -decimalPlaces)}.${digits.slice(-decimalPlaces)}`
}
