import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

/** 版本号由部署环境通过 APP_VERSION 注入，本地未注入时显示 dev。 */
const APP_VERSION = (process.env.APP_VERSION?.trim() || 'dev').replace(/^v/, '')

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(APP_VERSION),
  },
  server: {
    port: 5173,
    host: '127.0.0.1',
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ingest': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
