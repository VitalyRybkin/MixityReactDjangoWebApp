import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'

import Login from './Login.jsx'

vi.mock('../components/ThemeToggle.jsx', () => ({ default: () => null }))

it('shows and hides the typed password without submitting the login form', async () => {
    const container = document.createElement('div')
    const root = createRoot(container)
    const client = new QueryClient()
    document.body.appendChild(container)
    try {
        await act(async () =>
            root.render(
                <MemoryRouter>
                    <QueryClientProvider client={client}>
                        <Login />
                    </QueryClientProvider>
                </MemoryRouter>,
            ),
        )
        const password = container.querySelector('input[autocomplete="current-password"]')
        const submit = vi.fn()
        password.form.addEventListener('submit', submit)
        expect(password.type).toBe('password')

        await act(async () => {
            const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
            for (const input of container.querySelectorAll('input')) {
                setValue.call(input, input === password ? 'example-Pass1' : 'example')
                input.dispatchEvent(new Event('input', { bubbles: true }))
            }
        })

        await act(async () => container.querySelector('[aria-label="Показать пароль"]').click())
        expect(password.type).toBe('text')
        expect(password.value).toBe('example-Pass1')

        await act(async () => container.querySelector('[aria-label="Скрыть пароль"]').click())
        expect(password.type).toBe('password')
        expect(password.value).toBe('example-Pass1')
        expect(submit).not.toHaveBeenCalled()
    } finally {
        await act(async () => root.unmount())
        container.remove()
    }
})
