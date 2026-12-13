import { useId, useState } from 'react'

import MoreVertIcon from '@mui/icons-material/MoreVert'
import Menu from '@mui/material/Menu'
import MenuItem from '@mui/material/MenuItem'

import IconAction from '../../../components/ui/buttons/IconAction.jsx'

const label = 'Файлы закрытия'
const menuViewportMargin = 16

export default function BasicMenu({ files, disabled }) {
    const [anchor, setAnchor] = useState({ element: null, menuWidth: 192 })
    const id = useId()
    const buttonId = `${id}-button`
    const menuId = `${id}-menu`
    const open = Boolean(anchor.element)
    const availableFiles = files.filter(({ file }) => file)
    const closeMenu = () => setAnchor((current) => ({ ...current, element: null }))

    const openMenu = (event) => {
        const element = event.currentTarget
        const viewportWidth = element.ownerDocument.defaultView.innerWidth
        const availableWidth = Math.floor(viewportWidth - element.getBoundingClientRect().left - menuViewportMargin)

        setAnchor({ element, menuWidth: Math.min(192, Math.max(128, availableWidth)) })
    }

    if (!availableFiles.length) return null

    return (
        <>
            <IconAction
                id={buttonId}
                disabled={disabled}
                title={open ? '' : label}
                aria-label={label}
                aria-haspopup="menu"
                aria-expanded={open}
                aria-controls={open ? menuId : undefined}
                onClick={openMenu}
            >
                <MoreVertIcon fontSize="small" />
            </IconAction>
            <Menu
                anchorEl={anchor.element}
                open={open}
                onClose={closeMenu}
                anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
                transformOrigin={{ vertical: 'top', horizontal: 'left' }}
                marginThreshold={menuViewportMargin}
                data-row-tooltip-excluded
                slotProps={{
                    list: { id: menuId, 'aria-labelledby': buttonId },
                    paper: {
                        sx: (theme) => ({
                            width: anchor.menuWidth,
                            maxWidth: `calc(100vw - ${2 * menuViewportMargin}px)`,
                            maxHeight: 'min(216px, calc(100% - 96px))',
                            borderRadius: '4px',
                            bgcolor: theme.palette.mode === 'dark' ? '#2d2d2d' : 'background.paper',
                        }),
                    },
                }}
            >
                {availableFiles.map(({ id: fileId, file, file_name: fileName }) => (
                    <MenuItem
                        key={fileId}
                        component="a"
                        href={file}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={closeMenu}
                        sx={{ lineHeight: 1.5, whiteSpace: 'normal', overflowWrap: 'anywhere' }}
                    >
                        {fileName || `Файл ${fileId}`}
                    </MenuItem>
                ))}
            </Menu>
        </>
    )
}
