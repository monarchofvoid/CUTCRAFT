import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'path';

export default defineConfig(({ command }) => ({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      // Dev-only: rewrite Origin to the backend origin so its same-origin POST
      // guard accepts proxied mutations. The dev server binds 127.0.0.1 only;
      // production serving is same-origin from FastAPI and needs no rewrite.
      '/api': {
        target: 'http://127.0.0.1:8787',
        changeOrigin: true,
        ws: false,
        configure: (proxy) => {
          proxy.on('proxyReq', (proxyReq) => {
            proxyReq.setHeader('origin', 'http://127.0.0.1:8787');
          });
        },
      },
      // Media files (proxies/renders) are served by FastAPI too.
      // Without this, /media/* falls through to Vite's SPA fallback (text/html).
      '/media': {
        target: 'http://127.0.0.1:8787',
        changeOrigin: true,
        ws: false,
      },
    },
  },
  // Built assets are served by FastAPI from cutcraft/ui/dist under /static/dist/
  // (see api/app.py index + NoCacheStatic mount) — same-origin, single `cutcraft serve`.
  // Dev server stays at `/` so routes/proxy work unchanged.
  base: command === 'build' ? '/static/dist/' : '/',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: true,
    rollupOptions: {
      output: {
        manualChunks: {
          vue: ['vue', 'pinia', 'vue-router', '@vueuse/core'],
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['src/**/*.test.ts'],
    setupFiles: ['./src/setupTests.ts'],
  },
}));
