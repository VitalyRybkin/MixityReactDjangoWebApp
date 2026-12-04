import { entityTableListSx } from '../styles/entityTableList.styles.js'

export const objectDetailWithContactListSx = {
    page: {
        ...entityTableListSx.responsivePage,
        overflowWrap: 'anywhere',
    },

    card: {
        width: '100%',
        borderRadius: 1,
    },

    header: {
        p: 3,
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'flex-start',
    },

    title: {
        color: 'text.secondary',
        fontWeight: 700,
        textTransform: 'uppercase',
        fontSize: '0.9rem',
    },

    cardContent: {
        p: 0,
    },

    loading: {
        py: 6,
        display: 'flex',
        justifyContent: 'center',
    },

    row: {
        px: 3,
        py: 2.5,
    },

    fieldLabel: {
        display: 'block',
        color: 'text.disabled',
        fontWeight: 700,
        textTransform: 'uppercase',
        mb: 0.5,
        fontSize: '0.85rem',
    },

    fieldValue: {
        color: 'text.primary',
        fontSize: '1.2rem',
        lineHeight: 1.1,
    },
}
