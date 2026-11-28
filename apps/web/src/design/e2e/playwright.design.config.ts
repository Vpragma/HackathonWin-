import { defineConfig } from "@playwright/test";

// Проба направлений дизайна на живом экране. Владелец — designer.
// Запуск из apps/web:  npx playwright test --config src/design/e2e/playwright.design.config.ts
// Браузеры не скачиваем: установленный Edge. Сборка на заглушке API — в .cache/design-live (не трогает dist-mock
// dev-web), просмотр — на порту 8277 (база designer 8270 + 7). Сервис поднимает и гасит сам Playwright.
const port = 8277;
const outDir = "../../.cache/design-live";

export default defineConfig({
  testDir: ".",
  testMatch: "*.design.spec.ts",
  timeout: 60_000,
  expect: { timeout: 5_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  outputDir: "../../../../.cache/design-test-results",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: "msedge",
    locale: "ru-RU",
    timezoneId: "Europe/Minsk",
    trace: "off",
  },
  projects: [
    { name: "1440", use: { viewport: { width: 1440, height: 900 } } },
    { name: "390", use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
  ],
  webServer: {
    cwd: "../../..",
    command:
      `node node_modules/vite/bin/vite.js build --mode mock --outDir ${outDir} --emptyOutDir --logLevel warn` +
      ` && node node_modules/vite/bin/vite.js preview --mode mock --outDir ${outDir} --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}/`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: "ignore",
    stderr: "pipe",
  },
});
