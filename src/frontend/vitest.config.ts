import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import path from 'path'

// Reine Unit-Tests (jsdom) – bewusst eigene Config, damit die Vite-Dev-/Build-Config
// (Proxy, Tauri, Tailwind-Plugin) davon unberührt bleibt.
export default defineConfig({
  plugins: [react()],
  // Pfad-Alias wie in vite.config.ts (shadcn/ui: @/components, @/lib)
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
