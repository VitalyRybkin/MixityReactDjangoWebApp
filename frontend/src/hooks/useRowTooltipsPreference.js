import { useState } from 'react'

const legacyStorageKey = 'row_tooltips_enabled'

export function useRowTooltipsPreference(list) {
    const storageKey = `${legacyStorageKey}:${list}`
    const [enabled, setEnabled] = useState(() => {
        try {
            const saved = localStorage.getItem(storageKey) ?? localStorage.getItem(legacyStorageKey)
            return saved !== 'false'
        } catch {
            return true
        }
    })

    const updateEnabled = (nextEnabled) => {
        setEnabled(nextEnabled)
        try {
            localStorage.setItem(storageKey, String(nextEnabled))
        } catch {
            // The switch stays usable when browser storage is unavailable.
        }
    }

    return [enabled, updateEnabled]
}
