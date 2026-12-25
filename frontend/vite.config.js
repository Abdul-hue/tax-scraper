import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
    plugins: [react()],
    server: {
        port: 3412,
        // Proxy is only used in local dev — in production, nginx routes /api to FastAPI on 8000
        proxy: {
            '/api': {
                target: 'http://localhost:8000',
                changeOrigin: true,
                rewrite: (path) => path.replace(/^\/api/, ''),
                // 5 min: Rightmove/IDU/EIIR requests can run longer than 2 min
                timeout: 300000,
                proxyTimeout: 300000,
            },
            '/static': {
                target: 'http://localhost:8000',
                changeOrigin: true,
            }
        }
    }
})
