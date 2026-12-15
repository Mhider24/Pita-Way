import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 3000,
    strictPort: true,
    fs: {
      strict: true,
      deny: ['.env', '.env.*', '*.{crt,pem,key,pfx}', '**/.git/**', '**/.venv/**',
        '**/*.{db,db-*,sqlite,sqlite3,csv,log,joblib,parquet,xlsx}', '**/runs/**',
        fileURLToPath(new URL('./data', import.meta.url)).split('\\').join('/') + '/**'],
    },
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
