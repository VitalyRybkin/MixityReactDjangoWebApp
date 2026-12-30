// Login page that exchanges credentials for stored authentication tokens.
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import VisibilityIcon from '@mui/icons-material/Visibility'
import VisibilityOffIcon from '@mui/icons-material/VisibilityOff'
import { Alert, Box, Button, Container, IconButton, InputAdornment, Paper, TextField, Typography } from '@mui/material'

import { useQueryClient } from '@tanstack/react-query'

import api, { startAuthSession } from '../api.js'
import ThemeToggle from '../components/ThemeToggle.jsx'

const sx = {
    page: { minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' },
    toggle: { position: 'fixed', top: 20, right: 20, zIndex: 10 },
    card: { p: { xs: 4, md: 6 }, textAlign: 'center', borderRadius: 4 },
    form: { display: 'flex', flexDirection: 'column', gap: 3, mt: 3 },
    submit: { py: 1.4, borderRadius: 3, fontWeight: 600, textTransform: 'none' },
}

// Renders the login form, loading state, and authentication errors.
const Login = () => {
    const navigate = useNavigate()
    const queryClient = useQueryClient()
    const [username, setUsername] = useState('')
    const [password, setPassword] = useState('')
    const [showPassword, setShowPassword] = useState(false)
    const [error, setError] = useState('')
    const [loading, setLoading] = useState(false)

    // Requests tokens, stores them on success, and redirects home or shows an error.
    const onSubmit = async (e) => {
        e.preventDefault()
        setError('')
        setLoading(true)

        try {
            const res = await api.post('/api/auth/token/', {
                username,
                password,
            })

            // Invalidate old in-flight API responses before cancelling the old cache.
            startAuthSession(res.data.access, res.data.refresh)
            await queryClient.cancelQueries()
            queryClient.clear()

            navigate('/', { replace: true })
        } catch (err) {
            if (!err.response) {
                setError('Сеть недоступна. Отсутствует соединение с сервером.')
            } else if (err.response.status === 401) {
                setError('Неправильный логин или пароль.')
            } else if (err.response.status === 429) {
                setError('Слишком много попыток входа. Попробуйте позже.')
            } else {
                setError('Войти не удалось. Попробуйте позже.')
            }
        } finally {
            setLoading(false)
        }
    }

    return (
        <Box sx={sx.page}>
            <Box sx={sx.toggle}>
                <ThemeToggle />
            </Box>

            <Container maxWidth="sm">
                <Paper elevation={10} sx={sx.card}>
                    <Typography variant="h4" sx={{ fontWeight: 700 }}>
                        Вход
                    </Typography>

                    {error && (
                        <Alert severity="error" sx={{ mt: 3 }}>
                            {error}
                        </Alert>
                    )}

                    <Box component="form" sx={sx.form} onSubmit={onSubmit}>
                        <TextField
                            label="Логин"
                            value={username}
                            onChange={
                                // Keeps the username state in sync with the input.
                                (e) => setUsername(e.target.value)
                            }
                            autoComplete="username"
                            fullWidth
                            required
                        />

                        <TextField
                            label="Пароль"
                            type={showPassword ? 'text' : 'password'}
                            value={password}
                            onChange={
                                // Keeps the password state in sync with the input.
                                (e) => setPassword(e.target.value)
                            }
                            autoComplete="current-password"
                            slotProps={{
                                input: {
                                    endAdornment: (
                                        <InputAdornment position="end">
                                            <IconButton
                                                type="button"
                                                edge="end"
                                                aria-label={showPassword ? 'Скрыть пароль' : 'Показать пароль'}
                                                onMouseDown={(event) => event.preventDefault()}
                                                onClick={() => setShowPassword((visible) => !visible)}
                                            >
                                                {showPassword ? <VisibilityOffIcon /> : <VisibilityIcon />}
                                            </IconButton>
                                        </InputAdornment>
                                    ),
                                },
                            }}
                            fullWidth
                            required
                        />

                        <Button type="submit" variant="contained" size="large" sx={sx.submit} disabled={loading}>
                            {loading ? 'Вход...' : 'Войти'}
                        </Button>
                    </Box>
                </Paper>
            </Container>
        </Box>
    )
}

export default Login
