import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import tailwindcss from '@tailwindcss/vite';
import { readFileSync } from 'node:fs';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

function offlineShell(): Plugin {
  return {
    name: 'niyojan-offline-shell',
    apply: 'build',
    enforce: 'post',
    generateBundle(_options, bundle) {
      const assets = Object.keys(bundle).filter((name) =>
        name.startsWith('assets/') && !name.startsWith('assets/ReliefSceneRenderer-'),
      ).sort();
      const worker = readFileSync(new URL('./offline-worker.js', import.meta.url), 'utf8');
      const version = createHash('sha256').update(worker + JSON.stringify(assets)).digest('hex');
      this.emitFile({
        type: 'asset',
        fileName: 'offline-worker.js',
        source: worker.replace('__NIYOJAN_OFFLINE_SHELL__', JSON.stringify({ version, assets })),
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), offlineShell()],
  optimizeDeps: { include: ['three'] },
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  preview: {
    proxy: {
      '/v1': {
        target: process.env.VITE_DEV_API_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/v1': {
        target: process.env.VITE_DEV_API_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});
