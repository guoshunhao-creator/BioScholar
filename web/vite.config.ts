import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  resolve: {
    // ../tools 下的组件也使用 web/node_modules 里的 React
    dedupe: ['react', 'react-dom'],
  },
  server: {
    port: 25274,
    proxy: {
      '/api': {
        target: 'http://localhost:28922',
        changeOrigin: true,
      },
    },
  },
})
