export const objectListViewRowSx = {
    row: {
        display: { xs: 'block', md: 'table-row' },
        cursor: 'pointer',
        p: { xs: 1.5, sm: 2, md: 0 },
        bgcolor: { xs: 'background.paper', md: 'transparent' },
        borderWidth: { xs: '1px', md: 0 },
        borderStyle: 'solid',
        borderColor: 'divider',
        borderRadius: { xs: 1, md: 0 },

        '& > .MuiTableCell-root': {
            display: { xs: 'block', md: 'table-cell' },
            py: { xs: 0, md: 1 },
            px: { xs: 0, md: 2 },
            borderBottomWidth: { xs: 0, md: '1px' },
            borderBottomColor: 'divider',
            overflowWrap: 'anywhere',
        },

        '& .MuiIconButton-root': {
            minWidth: { xs: 44, md: 'auto' },
            minHeight: { xs: 44, md: 'auto' },
        },
    },

    titleCell: {
        width: { md: 220 },
        maxWidth: { md: 220 },
        fontSize: { xs: '1rem', md: '0.875rem' },
        fontWeight: 600,
        verticalAlign: 'middle',
    },

    detailsCell: {
        color: 'text.secondary',
        verticalAlign: 'middle',
    },

    details: {
        display: 'flex',
        flexDirection: 'column',
        gap: 0.75,
        width: '100%',
        pt: { xs: 0.5, md: 0 },
        '&:empty': {
            display: 'none',
        },
    },

    detailsRow: {
        display: 'flex',
        flexDirection: { xs: 'column', md: 'row' },
        flexWrap: 'wrap',
        alignItems: { xs: 'flex-start', md: 'center' },
        gap: { xs: 0.5, md: 1 },
        width: '100%',

        '& > *': {
            maxWidth: '100%',
        },

        '& > [aria-hidden="true"]': {
            display: { xs: 'none', md: 'inline' },
        },
    },

    actionsCell: {
        width: { md: 100 },
        whiteSpace: 'nowrap',
        verticalAlign: 'middle',
    },

    actions: {
        mt: { xs: 1.5, md: 0 },
        pt: { xs: 1, md: 0 },
        borderTopWidth: { xs: '1px', md: 0 },
        borderTopStyle: 'solid',
        borderColor: 'divider',
    },
}
