import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const backend = process.env.STOREFRONT_BACKEND || 'http://127.0.0.1:8000';

export default defineConfig({
  server: {
    fs: {
      allow: [
        fileURLToPath(new URL('./', import.meta.url)),
        fileURLToPath(new URL('../assets/', import.meta.url)),
      ],
    },
    proxy: Object.fromEntries(
      ['/api', '/images', '/auth', '/callback', '/mcp', '/.well-known'].map((path) => [path, backend]),
    ),
  },
});
