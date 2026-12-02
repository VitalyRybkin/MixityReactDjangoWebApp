import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { useExcelExport } from './useExcelExport.js'

const deferred = () => {
    let resolve
    const promise = new Promise((resolvePromise) => {
        resolve = resolvePromise
    })
    return { promise, resolve }
}

let root
let current
let options

function Harness() {
    current = useExcelExport(options)
    return null
}

beforeEach(() => {
    root = createRoot(document.createElement('div'))
    options = {
        fetchRows: vi.fn(),
        writeFile: vi.fn(),
        onEmpty: vi.fn(),
        onSuccess: vi.fn(),
        onError: vi.fn(),
    }
})

afterEach(async () => {
    await act(async () => root.unmount())
})

it('blocks duplicate exports and uses the same filter snapshot through file writing', async () => {
    const filters = { dateFrom: '2026-11-01', directions: ['delivery'] }
    const original = { dateFrom: '2026-11-01', directions: ['delivery'] }
    const rows = [{ id: 21 }]
    const response = deferred()
    const file = deferred()
    options.fetchRows.mockReturnValue(response.promise)
    options.writeFile.mockReturnValue(file.promise)
    await act(async () => root.render(<Harness />))

    let exportTask
    await act(async () => {
        exportTask = current.runExport(filters)
        expect(current.isExportInProgress()).toBe(true)
        await current.runExport(filters)
    })
    expect(current.isExporting).toBe(true)
    expect(options.fetchRows).toHaveBeenCalledExactlyOnceWith(original)
    const snapshot = options.fetchRows.mock.calls[0][0]
    expect(snapshot).not.toBe(filters)

    filters.dateFrom = '2026-11-10'
    filters.directions.push('return')
    await act(async () => response.resolve(rows))
    expect(options.writeFile).toHaveBeenCalledExactlyOnceWith(rows, original)
    expect(options.writeFile.mock.calls[0][1]).toBe(snapshot)
    expect(options.onSuccess).not.toHaveBeenCalled()
    expect(current.isExporting).toBe(true)
    await act(async () => current.runExport(filters))
    expect(options.fetchRows).toHaveBeenCalledTimes(1)

    await act(async () => {
        file.resolve()
        await exportTask
    })
    expect(options.onSuccess).toHaveBeenCalledExactlyOnceWith(rows)
    expect(current.isExportInProgress()).toBe(false)
    expect(current.isExporting).toBe(false)
})

it('reports an empty result without starting file creation', async () => {
    options.fetchRows.mockResolvedValue([])
    await act(async () => root.render(<Harness />))
    await act(async () => current.runExport({}))

    expect(options.onEmpty).toHaveBeenCalledOnce()
    expect(options.writeFile).not.toHaveBeenCalled()
    expect(options.onSuccess).not.toHaveBeenCalled()
    expect(options.onError).not.toHaveBeenCalled()
    expect(current.isExportInProgress()).toBe(false)
    expect(current.isExporting).toBe(false)
})

it.each(['fetchRows', 'writeFile'])('reports %s failures and allows a retry', async (step) => {
    const rows = [{ id: 21 }]
    const error = new Error('Export failed')
    options.fetchRows.mockResolvedValue(rows)
    options[step].mockRejectedValueOnce(error)
    await act(async () => root.render(<Harness />))
    await act(async () => current.runExport({}))

    expect(options.onError).toHaveBeenCalledExactlyOnceWith(error)
    expect(options.onSuccess).not.toHaveBeenCalled()
    expect(options.onEmpty).not.toHaveBeenCalled()
    expect(current.isExportInProgress()).toBe(false)
    expect(current.isExporting).toBe(false)

    await act(async () => current.runExport({}))
    expect(options.fetchRows).toHaveBeenCalledTimes(2)
    expect(options.onSuccess).toHaveBeenCalledExactlyOnceWith(rows)
})
