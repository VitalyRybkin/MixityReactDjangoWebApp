import { useRef, useState } from 'react'

import dayjs from 'dayjs'

const normalizeStoredValue = (value, defaultValue) => {
    if (typeof defaultValue === 'boolean') {
        return value === true || value === 'true'
    }

    return value
}

const loadFiltersFromStorage = (storageKey, defaults) => {
    if (!storageKey) {
        return { ...defaults }
    }

    try {
        const saved = localStorage.getItem(storageKey)

        if (!saved) {
            return { ...defaults }
        }

        const parsed = JSON.parse(saved)

        return Object.keys(defaults).reduce((result, field) => {
            const storedValue = parsed[field]

            result[field] =
                storedValue !== undefined ? normalizeStoredValue(storedValue, defaults[field]) : defaults[field]

            return result
        }, {})
    } catch (error) {
        console.error('Failed to load filters:', error)
        return { ...defaults }
    }
}

const saveFiltersToStorage = (storageKey, filters) => {
    if (!storageKey) {
        return
    }

    try {
        localStorage.setItem(storageKey, JSON.stringify(filters))
    } catch (error) {
        console.error('Failed to save filters:', error)
    }
}

const clampRange = (filters, field) => {
    const { dateFrom, dateTo } = filters
    if (!dateFrom || !dateTo || dateFrom <= dateTo) return filters

    return {
        ...filters,
        [field]: field === 'dateTo' ? dateFrom : dateTo,
        selectedPreset: null,
    }
}

export function useFilters(initialDefaults, storageKey = null, { clampDateRange = false, refreshDateTo = false } = {}) {
    const loadInitialFilters = () => {
        const saved = loadFiltersFromStorage(storageKey, initialDefaults)
        if (refreshDateTo && saved.dateTo !== initialDefaults.dateTo) {
            saved.dateTo = initialDefaults.dateTo
            if ('selectedPreset' in saved) saved.selectedPreset = null
        }
        return clampDateRange ? clampRange(saved, 'dateFrom') : saved
    }

    const [filters, setFilters] = useState(loadInitialFilters)
    const [draftFilters, setDraftFilters] = useState(filters)
    const lastEditedDate = useRef('dateFrom')

    const applyFilters = () => {
        const nextFilters = { ...draftFilters }
        const applied = clampDateRange ? clampRange(nextFilters, lastEditedDate.current) : nextFilters

        if (applied !== nextFilters) setDraftFilters(applied)
        setFilters(applied)
        saveFiltersToStorage(storageKey, applied)
    }

    const handleDraftFilterChange = (field, value) => {
        const isDateField = field === 'dateFrom' || field === 'dateTo'
        if (isDateField) lastEditedDate.current = field

        setDraftFilters((prev) => ({
            ...prev,
            [field]: isDateField && value && !clampDateRange ? dayjs(value).format('YYYY-MM-DD') : value,
            ...(isDateField ? { selectedPreset: null } : {}),
        }))
    }

    const handleDateBlur = (field) => {
        if (clampDateRange) setDraftFilters((prev) => clampRange(prev, field))
    }

    const resetFilters = () => {
        const nextFilters = { ...initialDefaults }
        if (refreshDateTo) {
            const { dateFrom, dateTo } = clampRange(draftFilters, lastEditedDate.current)
            Object.assign(nextFilters, { dateFrom, dateTo })
            if ('selectedPreset' in nextFilters) nextFilters.selectedPreset = null
        }

        setFilters(nextFilters)
        setDraftFilters(nextFilters)

        if (refreshDateTo) {
            saveFiltersToStorage(storageKey, nextFilters)
        } else if (storageKey) {
            localStorage.removeItem(storageKey)
        }
    }

    return {
        filters,
        draftFilters,
        setDraftFilters,
        applyFilters,
        resetFilters,
        handleDraftFilterChange,
        handleDateBlur,
    }
}
