import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { viteSingleFile } from 'vite-plugin-singlefile';

// `npm run build` writes ONE html file (script, css and fonts inlined) into the Python package that serves it.
// `npm run dev` proxies /api to a running `oqa dashboard` so the page can be edited against real data.
export default defineConfig({
  plugins: [react(), viteSingleFile()],
  base: './',
  build: { outDir: '../oqa/dashboard/web', emptyOutDir: true },
  server: { host: '127.0.0.1', proxy: { '/api': 'http://127.0.0.1:8787' } },
});
