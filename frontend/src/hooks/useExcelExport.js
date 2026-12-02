import { useCallback, useRef, useState } from 'react'

export function useExcelExport({ fetchRows, writeFile, onEmpty, onSuccess, onError }) {
    const [isExporting, setIsExporting] = useState(false)
    const exportInProgress = useRef(false)
    const isExportInProgress = useCallback(() => exportInProgress.current, [])

    const runExport = useCallback(
        async (filters) => {
            if (exportInProgress.current) return

            exportInProgress.current = true
            setIsExporting(true)

            try {
                const snapshot = structuredClone(filters)
                const rows = await fetchRows(snapshot)
                if (!Array.isArray(rows)) throw new TypeError('Expected export rows to be an array')

                if (rows.length === 0) {
                    onEmpty?.()
                    return
                }

                await writeFile(rows, snapshot)
                onSuccess?.(rows)
            } catch (error) {
                if (onError) {
                    onError(error)
                } else {
                    throw error
                }
            } finally {
                exportInProgress.current = false
                setIsExporting(false)
            }
        },
        [fetchRows, writeFile, onEmpty, onSuccess, onError],
    )

    return { runExport, isExporting, isExportInProgress }
}
