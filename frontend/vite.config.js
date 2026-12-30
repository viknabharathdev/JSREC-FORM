import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwind from '@tailwindcss/vite';

const envDir = fileURLToPath(new URL('..', import.meta.url));
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, envDir, 'JSREC_');
  return {
    envDir, plugins: [react(), tailwind()],
    server: {
      port: 5173, strictPort: true,
      proxy: { '/api': { target: `http://127.0.0.1:${Number(env.JSREC_PORT || 5000)}` } },
    },
  };
});
