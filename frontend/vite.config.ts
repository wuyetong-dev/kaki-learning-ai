import { defineConfig, type UserConfig } from 'vite';

// start.ps1 显式传入端口。已经打开的开发入口也可以接上同一个学习服务。
async function apiPort() {
  if (process.env.KAKI_API_PORT) return process.env.KAKI_API_PORT;
  try {
    const response = await fetch('http://127.0.0.1:18001/api/health', {signal: AbortSignal.timeout(1000)});
    const info = response.ok && await response.json();
    if (info?.version === 'kaki-edu-2' && info.isolated === false) return '18001';
  } catch {
    // 日常服务通常只监听默认端口。
  }
  return '8001';
}

export default defineConfig(async ({command}): Promise<UserConfig> => {
  const port = command === 'serve' ? await apiPort() : '8001';
  const service = 'http://127.0.0.1:' + port;
  return {
    appType: 'spa',
    publicDir: 'public',
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': { target: service, changeOrigin: false },
        '/media': { target: service, changeOrigin: false },
      },
    },
    build: { outDir: 'dist', emptyOutDir: true },
  };
});
