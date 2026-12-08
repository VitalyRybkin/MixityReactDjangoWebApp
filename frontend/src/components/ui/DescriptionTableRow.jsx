import { useState } from 'react'

import { TableRow, Tooltip } from '@mui/material'

export default function DescriptionTableRow({ description, objectTooltip, ...rowProps }) {
    const [activeTooltip, setActiveTooltip] = useState(null)
    const descriptionText = description?.trim()
    const title = activeTooltip === 'object' ? objectTooltip : descriptionText

    const getTooltip = (target) => {
        if (target.closest?.('[data-row-tooltip-excluded]')) return null
        if (target.closest?.('[data-row-tooltip-object]')) return objectTooltip ? 'object' : null
        return descriptionText ? 'description' : null
    }

    return (
        <Tooltip
            title={title}
            describeChild
            followCursor
            placement="top"
            open={Boolean(activeTooltip && title)}
            onOpen={(event) => setActiveTooltip(getTooltip(event.target))}
            onClose={() => setActiveTooltip(null)}
            slotProps={{
                tooltip: {
                    sx: {
                        whiteSpace: 'pre-wrap',
                        overflowWrap: 'anywhere',
                        ...(activeTooltip === 'description' && { maxWidth: 'min(400px, calc(100vw - 32px))' }),
                    },
                },
                transition: { timeout: { exit: 0 } },
            }}
        >
            <TableRow
                {...rowProps}
                title={undefined}
                onMouseOver={(event) => {
                    if (activeTooltip) setActiveTooltip(getTooltip(event.target))
                }}
            />
        </Tooltip>
    )
}
