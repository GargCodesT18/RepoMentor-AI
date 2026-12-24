import { defineConfig } from '@playwright/test';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';

const root = fileURLToPath(new URL('../..', import.meta.url));
const python = process.env.REPOMENTOR_PYTHON ?? 'python';
const apiPort = Number(process.env.REPOMENTOR_E2E_API_PORT ?? 8091);
const webPort = 4181;
const browser = process.env.PLAYWRIGHT_BROWSER_CHANNEL;
const offline = process.env.REPOMENTOR_E2E_OFFLINE === '1';
const server = offline ? 'apps.web.e2e.offline_server:app' : 'apps.api.main:app';
const production = process.env.REPOMENTOR_E2E_PRODUCTION === '1';
const baseURL = `http://127.0.0.1:${production ? apiPort : webPort}`;
export default defineConfig({
  testDir: './e2e', testMatch: offline ? 'offline.spec.ts' : 'workbench.spec.ts', timeout: 180_000, workers: 1,
  expect: { timeout: 12_000 },
  use: { baseURL, channel:browser, acceptDownloads:true, trace:'retain-on-failure',
    launchOptions:{args:['--enable-unsafe-swiftshader']},
  },
  webServer: [
    {
      command:`"${python}" -m uvicorn ${server} --host 127.0.0.1 --port ${apiPort}`,
      cwd:root, url:`http://127.0.0.1:${apiPort}/api/ready`,
      env:{REPOMENTOR_WEB_DATA_DIR:`.pytest_cache/e2e-${randomUUID()}`, REPOMENTOR_WEB_ALLOWED_ORIGINS:baseURL,REPOMENTOR_WEB_ALLOW_HOSTED:'false'},
      timeout:90_000, reuseExistingServer:false,
    },
    ...production ? [] : [{
      command:`npm run dev -- --port ${webPort} --strictPort`, url:`http://127.0.0.1:${webPort}`,
      env:{REPOMENTOR_API_TARGET:`http://127.0.0.1:${apiPort}`}, timeout:30_000, reuseExistingServer:false,
    }],
  ],
});
