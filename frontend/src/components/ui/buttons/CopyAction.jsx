import ContentCopyOutlinedIcon from '@mui/icons-material/ContentCopyOutlined'
import CircularProgress from '@mui/material/CircularProgress'

import IconAction from './IconAction.jsx'

export default function CopyAction({ title = 'Копировать', loading = false, disabled = false, ...props }) {
    return (
        <IconAction title={title} aria-label={title} disabled={disabled || loading} {...props}>
            {loading ? <CircularProgress size={20} /> : <ContentCopyOutlinedIcon fontSize="small" />}
        </IconAction>
    )
}
