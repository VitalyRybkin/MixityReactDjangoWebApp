import { useEffect, useState, useSyncExternalStore } from 'react'
import { flushSync } from 'react-dom'
import { useNavigate } from 'react-router-dom'

import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import CloseIcon from '@mui/icons-material/Close'
import NotificationsOutlinedIcon from '@mui/icons-material/NotificationsOutlined'
import {
    Alert,
    Badge,
    Button,
    CircularProgress,
    Divider,
    IconButton,
    List,
    ListItem,
    ListItemButton,
    Popover,
    Stack,
    ToggleButton,
    ToggleButtonGroup,
    Tooltip,
    Typography,
} from '@mui/material'

import { onlineManager } from '@tanstack/react-query'

import { notificationPath } from './navigation.js'
import {
    isOnline,
    useNotifications,
    useReadAllNotifications,
    useReadNotification,
    useUnreadCount,
} from './notifications.queries.js'

function subscribeOnline(update) {
    // The browser may already be offline when Query's manager starts up.
    window.addEventListener('online', update)
    const unsubscribe = onlineManager.subscribe(update)
    return () => {
        window.removeEventListener('online', update)
        unsubscribe()
    }
}

function NotificationItem({ item, onSelect }) {
    const path = notificationPath(item)

    return (
        <ListItem disablePadding divider>
            <ListItemButton
                component="button"
                type="button"
                disabled={!path && item.is_read}
                onClick={() => onSelect(item, path)}
                sx={{
                    py: 1.5,
                    flexDirection: 'column',
                    alignItems: 'stretch',
                    overflowWrap: 'anywhere',
                    bgcolor: item.is_read ? 'transparent' : 'action.selected',
                    '&.Mui-disabled': { opacity: 1 },
                }}
            >
                <Typography component="span" variant="body2" fontWeight={item.is_read ? 400 : 600}>
                    {item.title}
                </Typography>
                <Typography component="span" variant="body2" color="text.secondary">
                    {item.message}
                </Typography>
                <Stack component="span" direction="row" spacing={1} alignItems="baseline" mt={0.5}>
                    <Typography component="time" dateTime={item.created_at} variant="caption" color="text.secondary">
                        {new Date(item.created_at).toLocaleString('ru-RU', { dateStyle: 'short', timeStyle: 'short' })}
                    </Typography>
                    {!item.is_read && (
                        <Typography component="span" variant="caption" color="primary" fontWeight={600}>
                            Новое
                        </Typography>
                    )}
                </Stack>
            </ListItemButton>
        </ListItem>
    )
}

function NotificationPanel({ count, onClose }) {
    const navigate = useNavigate()
    const [page, setPage] = useState(1)
    const [filter, setFilter] = useState('all')
    const unreadOnly = filter === 'unread'
    const [resettingUnread, setResettingUnread] = useState(false)
    const history = useNotifications(page, unreadOnly ? false : undefined, !resettingUnread)
    const read = useReadNotification()
    const readAll = useReadAllNotifications()
    const online = useSyncExternalStore(subscribeOnline, isOnline)
    const unreadOnPage = history.data?.results.some((item) => !item.is_read)

    // A read in another tab can remove the last page of unread items.
    const pageGone = page > 1 && history.error?.response?.status === 404
    useEffect(() => {
        if (pageGone) setPage(1)
    }, [pageGone])

    const select = (item, path) => {
        if (!item.is_read) read.mutate(item.id)
        if (path) {
            onClose()
            navigate(path)
        }
    }

    const markAllRead = () => {
        if (!isOnline() || readAll.isPending) return

        if (!unreadOnly || page === 1) {
            readAll.mutate()
            return
        }

        // Suspend the old page before even a fast POST or socket event can invalidate it.
        // Leave the page in place on failure and fetch page one only after success.
        flushSync(() => setResettingUnread(true))
        readAll.mutate(undefined, {
            onSettled: (_, error) => {
                if (!error) setPage(1)
                setResettingUnread(false)
            },
        })
    }

    return (
        <>
            <Stack sx={{ p: 2, gap: 1 }}>
                <Stack direction="row" alignItems="center" justifyContent="space-between">
                    <Typography component="h2" variant="h6" id="notifications-heading">
                        Уведомления
                    </Typography>
                    <IconButton size="small" aria-label="Закрыть уведомления" onClick={onClose}>
                        <CloseIcon />
                    </IconButton>
                </Stack>
                <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap" gap={1}>
                    <ToggleButtonGroup
                        size="small"
                        exclusive
                        aria-label="Фильтр уведомлений"
                        value={filter}
                        onChange={(_, value) => {
                            if (!value) return
                            setFilter(value)
                            setPage(1)
                        }}
                    >
                        <ToggleButton value="all" disabled={readAll.isPending}>
                            Все
                        </ToggleButton>
                        <ToggleButton value="unread" disabled={readAll.isPending}>
                            Непрочитанные
                        </ToggleButton>
                    </ToggleButtonGroup>
                    <Button
                        size="small"
                        disabled={!online || readAll.isPending || (count.data === 0 && !unreadOnPage)}
                        onClick={markAllRead}
                    >
                        Прочитать все
                    </Button>
                </Stack>
                {readAll.isError && (
                    <Alert severity="error">Не удалось прочитать все уведомления. Попробуйте ещё раз.</Alert>
                )}
                {(count.isError || (history.isError && !pageGone)) && (
                    <Alert
                        severity="error"
                        action={
                            <Button
                                color="inherit"
                                size="small"
                                onClick={() => {
                                    if (count.isError) void count.refetch()
                                    if (history.isError) void history.refetch()
                                }}
                            >
                                Повторить
                            </Button>
                        }
                    >
                        {history.isError
                            ? 'Не удалось загрузить уведомления.'
                            : 'Не удалось узнать число непрочитанных.'}
                    </Alert>
                )}
            </Stack>
            <Divider />
            {history.isPending && (
                <CircularProgress size={24} aria-label="Загрузка уведомлений" sx={{ m: 3, alignSelf: 'center' }} />
            )}
            {history.data?.results.length === 0 && (
                <Typography role="status" variant="body2" color="text.secondary" textAlign="center" sx={{ p: 3 }}>
                    {unreadOnly ? 'Нет непрочитанных уведомлений' : 'Уведомлений пока нет'}
                </Typography>
            )}
            {history.data?.results.length > 0 && (
                <List disablePadding key={filter + page} sx={{ overflowY: 'auto' }}>
                    {history.data.results.map((item) => (
                        <NotificationItem key={item.id} item={item} onSelect={select} />
                    ))}
                </List>
            )}
            {(history.data?.next || page > 1) && (
                <Stack direction="row" justifyContent="center" alignItems="center" spacing={1} sx={{ py: 0.5 }}>
                    <IconButton
                        aria-label="Предыдущая страница"
                        disabled={readAll.isPending || page === 1}
                        onClick={() => setPage(page - 1)}
                    >
                        <ChevronLeftIcon />
                    </IconButton>
                    <Typography variant="body2" aria-live="polite">
                        Страница {page}
                    </Typography>
                    <IconButton
                        aria-label="Следующая страница"
                        disabled={readAll.isPending || !history.data?.next}
                        onClick={() => setPage(page + 1)}
                    >
                        <ChevronRightIcon />
                    </IconButton>
                </Stack>
            )}
        </>
    )
}

export default function NotificationBell() {
    const [anchor, setAnchor] = useState(null)
    const count = useUnreadCount(Boolean(anchor))
    const close = () => setAnchor(null)

    return (
        <>
            <Tooltip title="Уведомления">
                <IconButton
                    color="inherit"
                    aria-label={count.data ? `Уведомления, непрочитанных ${count.data}` : 'Уведомления'}
                    aria-haspopup="dialog"
                    aria-controls={anchor ? 'notifications-panel' : undefined}
                    aria-expanded={Boolean(anchor)}
                    onClick={(event) => setAnchor(event.currentTarget)}
                    sx={{ mr: 1 }}
                >
                    <Badge color="error" badgeContent={count.data || null} max={99}>
                        <NotificationsOutlinedIcon />
                    </Badge>
                </IconButton>
            </Tooltip>
            <Popover
                open={Boolean(anchor)}
                anchorEl={anchor}
                onClose={close}
                anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
                transformOrigin={{ vertical: 'top', horizontal: 'right' }}
                slotProps={{
                    paper: {
                        id: 'notifications-panel',
                        role: 'dialog',
                        'aria-modal': true,
                        'aria-labelledby': 'notifications-heading',
                        sx: { width: 420, maxHeight: 'min(640px, 85dvh)', display: 'flex', flexDirection: 'column' },
                    },
                }}
            >
                {anchor && <NotificationPanel count={count} onClose={close} />}
            </Popover>
        </>
    )
}
