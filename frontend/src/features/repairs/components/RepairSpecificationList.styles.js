export const repairSpecificationListSx = {
    emptyText: {
        px: 1,
        py: 1,
        color: 'text.secondary',
    },

    row: {
        py: 0.75,
        minWidth: 0,
        maxWidth: 1250,
    },

    fields: {
        display: 'grid',
        gridTemplateColumns: {
            xs: 'minmax(0, 1fr)',
            md: 'minmax(0, 1fr) 40px minmax(76px, 0.35fr) minmax(85px, 0.45fr) auto minmax(160px, 0.6fr) 48px',
        },
        gap: 0.75,
        alignItems: 'center',
        minWidth: 0,
    },

    itemField: {
        minWidth: 0,
        width: '100%',
    },

    quantityField: {
        width: '100%',
        minWidth: 0,
    },

    priceField: {
        width: '100%',
        minWidth: 0,
    },

    rebillableField: {
        m: 0,
        whiteSpace: 'nowrap',
        minWidth: 160,
    },

    deleteAction: {
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        width: 48,
    },

    totalFooter: {
        display: 'flex',
        alignItems: 'baseline',
        gap: 1.5,
        py: 1,
        px: 1,
        flexWrap: 'wrap',
    },

    totalValue: {
        color: 'warning.main',
        fontWeight: 700,
    },
}
