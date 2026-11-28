import { defineConfig } from "@playwright/test";

// Браузеры не скачиваем: используем установленный Edge (или Chrome через PW_CHANNEL=chrome).
const channel = process.env.PW_CHANNEL ?? "msedge";
const portBase = Number(process.env.HW_PORT_BASE ?? 8230);
// База + 7: не пересекается ни с сервисами (база + 0…3), ни с сервером разработки (+5) и просмотром (+6).
const port = portBase + 7;

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  expect: { timeout: 5_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel,
    locale: "ru-RU",
    timezoneId: "Europe/Minsk",
    trace: "off",
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 } } },
    { name: "mobile", use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
  ],
  // Сервис для теста поднимает и гасит сам Playwright: сборка на заглушке API и её просмотр.
  webServer: {
    command: `npm run build:mock && npm run preview:mock -- --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}/`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: "ignore",
    stderr: "pipe",
  },
});
