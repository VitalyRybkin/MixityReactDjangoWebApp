import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
    plugins: [react()],
    test: {
        environment: 'jsdom',
        setupFiles: ['./src/test/setup.js'],
        // Keep parallel jsdom workers from starving slower component tests.
        maxWorkers: 4,
    },
    server: {
        proxy: {
            '/ws/notifications/': {
                target: 'ws://127.0.0.1:8001',
                ws: true,
            },
            '/api': {
                target: 'http://127.0.0.1:8000',
                changeOrigin: true,
            },
            '/admin': {
                target: 'http://127.0.0.1:8000',
                changeOrigin: true,
            },
        },
    },
})
