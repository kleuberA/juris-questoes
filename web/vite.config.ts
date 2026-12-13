import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// O backend é o servidor Python (python -m provas app, porta 8765): a API de dados e as páginas de revisão e
// do mapa da lei. Em desenvolvimento (npm run dev) o Vite repassa essas rotas para ele.
const BACKEND = 'http://127.0.0.1:8765'
const repassar = { target: BACKEND, changeOrigin: true }

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': repassar, '/revisao.html': repassar, '/lei.html': repassar },
  },
})
