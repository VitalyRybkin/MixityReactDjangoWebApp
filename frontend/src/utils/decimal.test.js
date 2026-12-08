import { describe, expect, it } from 'vitest'

import { formatFixed, normalizeDecimal, parseFixed } from './decimal.js'

describe('decimal form values', () => {
    it.each([
        [0, '0'],
        ['0.000', '0'],
        ['0.50', '0.5'],
        [',5', '0.5'],
        ['0001,500', '1.5'],
        ['-0.1', null],
        ['0.51', null],
        ['1e-1', null],
        ['100000000', null],
        ['', null],
        [null, null],
    ])('normalizes %s without rounding', (value, expected) => {
        expect(normalizeDecimal(value, 8, 1)).toBe(expected)
    })

    it('converts exact decimal units beyond safe integer range', () => {
        expect(parseFixed('99999999999999999,02', 2)).toBe(9999999999999999902n)
        expect(parseFixed('0.005', 2)).toBeNull()
        expect(formatFixed(-1n, 2)).toBe('-0.01')
        expect(formatFixed(9999999999999999902n, 2)).toBe('99999999999999999.02')
    })
})
