import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
  },
  {
    // shadcn/ui- und Notra-Registry-Komponenten exportieren Varianten/Hooks neben der Komponente
    files: [
      'src/components/ui/**/*.tsx',
      'src/components/sidebar/**/*.tsx',
      'src/components/status-badge/**/*.tsx',
      'src/components/tooltip/**/*.tsx',
      'src/components/button/**/*.tsx',
    ],
    rules: { 'react-refresh/only-export-components': 'off' },
  },
])
