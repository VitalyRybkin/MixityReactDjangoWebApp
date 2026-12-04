const documentGridRow = {
    display: { xs: 'grid', md: 'table-row' },
    gridTemplateColumns: '44px minmax(0, 1fr)',
    alignItems: 'center',
    pl: { xs: 0.5, md: 0 },
    pr: { xs: 1.5, md: 0 },
    py: { xs: 0.5, md: 0 },
    '& > .MuiTableCell-root': {
        borderBottomWidth: { xs: 0, md: '1px' },
        overflowWrap: 'anywhere',
    },
}

export const documentationListSx = {
    headerActions: {
        gap: { xs: 1, md: 2 },
        '& .MuiIconButton-root': {
            width: { xs: 44, md: 'auto' },
            height: { xs: 44, md: 'auto' },
        },
    },

    table: {
        display: { xs: 'grid', md: 'table' },
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: 1.5,
    },

    group: {
        display: { xs: 'block', md: 'table-row-group' },
        bgcolor: { xs: 'background.paper', md: 'transparent' },
        borderWidth: { xs: '1px', md: 0 },
        borderStyle: 'solid',
        borderColor: 'divider',
        borderRadius: { xs: 1, md: 0 },
        overflow: { xs: 'hidden', md: 'visible' },
        '& > :not(:last-child)': {
            borderBottomWidth: { xs: '1px', md: 0 },
            borderBottomStyle: 'solid',
            borderBottomColor: 'divider',
        },
    },

    tagRow: {
        ...documentGridRow,
        bgcolor: 'action.hover',
    },

    checkboxCell: {
        display: { xs: 'flex', md: 'table-cell' },
        justifyContent: 'center',
        width: { xs: 'auto', md: 48 },
        p: 0,
        '& .MuiCheckbox-root': {
            minWidth: { xs: 44, md: 'auto' },
            minHeight: { xs: 44, md: 'auto' },
        },
    },

    documentCheckboxCell: {
        gridRow: '1 / span 2',
    },

    tagCell: {
        px: { xs: 1, md: 2 },
        py: { xs: 0.5, md: 2 },
        fontWeight: 700,
    },

    documentRow: {
        ...documentGridRow,
        cursor: 'pointer',
    },

    titleCell: {
        px: { xs: 1, md: 2 },
        py: { xs: 0.5, md: 2 },
    },

    statusCell: {
        gridColumn: 2,
        px: { xs: 1, md: 2 },
        pt: { xs: 0, md: 2 },
        pb: { xs: 0.5, md: 2 },
        color: { xs: 'text.secondary', md: 'text.primary' },
    },

    missingStatus: {
        display: { xs: 'none', md: 'table-cell' },
    },

    documentButton: {
        font: 'inherit',
        color: 'inherit',
        textAlign: 'left',
        overflowWrap: 'anywhere',
        maxWidth: '100%',
        '&:hover': {
            textDecoration: 'underline',
        },
        '&.Mui-focusVisible': {
            outline: '2px solid',
            outlineColor: 'primary.main',
            outlineOffset: 2,
        },
    },
}
