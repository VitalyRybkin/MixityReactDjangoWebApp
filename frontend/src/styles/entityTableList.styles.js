export const entityTableListSx = {
    page: {
        p: 3,
    },

    responsivePage: {
        px: { xs: 0, sm: 2, md: 3 },
        pt: { xs: 0, sm: 2, md: 3 },
        pb: 3,
        '& > .MuiBreadcrumbs-root': {
            pl: { xs: 0, md: 2 },
        },
    },

    divider: {
        mb: 3,
    },

    loading: {
        py: 6,
        display: 'flex',
        justifyContent: 'center',
    },

    table: {
        minWidth: 800,
    },

    tableHead: {
        bgcolor: 'action.hover',
    },

    tableHeaderCell: {
        fontWeight: 700,
        color: 'text.secondary',
        fontSize: '0.75rem',
        verticalAlign: 'middle',
    },

    emptyCell: {
        py: 3,
        color: 'text.secondary',
    },
}
