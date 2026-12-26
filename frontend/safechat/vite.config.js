import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The server address can be changed in the app, so connect-src and img-src allow any http(s) address.
const headers = {
  'Content-Security-Policy':
    "default-src 'self'; connect-src 'self' http: https:; img-src 'self' data: blob: http: https:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
  'X-Frame-Options': 'DENY',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
}

export default defineConfig({
  plugins: [react()],
  preview: { headers },
})
