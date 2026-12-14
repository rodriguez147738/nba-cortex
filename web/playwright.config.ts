import { defineConfig } from '@playwright/test'

// Pruebas de extremo a extremo contra la API y el Gold reales (el equivalente de `pytest -m data`): arrancan la API
// y la web si no están ya arrancadas. Usan el Edge de Windows (channel msedge) para no descargar navegadores; en otro
// sistema, PLAYWRIGHT_CHANNEL=chrome o `npx playwright install chromium` y PLAYWRIGHT_CHANNEL=chromium.
// NBA_CORTEX_PYTHON: el Python del entorno virtual del proyecto (por defecto, `python` del PATH).
const python = process.env.NBA_CORTEX_PYTHON ?? 'python'

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: true,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:5173',
    channel: process.env.PLAYWRIGHT_CHANNEL ?? 'msedge',
    locale: 'es-ES',
    timezoneId: 'Europe/Madrid',
  },
  webServer: [
    {
      command: `"${python}" -m uvicorn src.api.main:app --port 8000`,
      cwd: '..',
      url: 'http://127.0.0.1:8000/health',
      reuseExistingServer: true,
      timeout: 60_000,
    },
    { command: 'npm run dev', url: 'http://127.0.0.1:5173', reuseExistingServer: true, timeout: 60_000 },
  ],
})
