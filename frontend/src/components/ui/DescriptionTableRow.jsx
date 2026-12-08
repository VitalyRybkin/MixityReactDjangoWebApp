import { useState } from 'react'

import { TableRow, Tooltip } from '@mui/material'

const descriptionHoverDelay = 250

export default function DescriptionTableRow({ description, objectTooltip, tooltipsEnabled = true, ...rowProps }) {
    if (!tooltipsEnabled) return <TableRow {...rowProps} />

    return <TooltipTableRow description={description} objectTooltip={objectTooltip} {...rowProps} />
}

function TooltipTableRow({ description, objectTooltip, ...rowProps }) {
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
            enterDelay={descriptionHoverDelay}
            enterNextDelay={descriptionHoverDelay}
            open={Boolean(activeTooltip && title)}
            onOpen={(event) => setActiveTooltip(getTooltip(event.target))}
            onClose={() => setActiveTooltip(null)}
            slotProps={{
                tooltip: {
                    sx: (theme) => ({
                        fontSize: theme.typography.pxToRem(14),
                        whiteSpace: 'pre-wrap',
                        overflowWrap: 'anywhere',
                        ...(activeTooltip === 'description' && { maxWidth: 'min(400px, calc(100vw - 32px))' }),
                        ...(activeTooltip === 'object' && {
                            backgroundColor: theme.palette.info.dark,
                            color: theme.palette.getContrastText(theme.palette.info.dark),
                        }),
                    }),
                },
                transition: { timeout: { exit: 0 } },
            }}
        >
            <TableRow
                {...rowProps}
                title={undefined}
                onMouseOver={(event) => {
                    const nextTooltip = getTooltip(event.target)
                    if (nextTooltip === 'object' || activeTooltip) setActiveTooltip(nextTooltip)
                }}
            />
        </Tooltip>
    )
}
