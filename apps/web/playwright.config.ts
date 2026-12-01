import { defineConfig, devices } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";
import path from "node:path";

// Браузеры не скачиваем: используем установленный Edge (или Chrome через PW_CHANNEL=chrome).
// Все сервисы поднимает и гасит сам Playwright (webServer); порты — от базы роли dev-web (8230):
//   банк А — база + 0, помощник — база + 1 (как в CONTRACTS.md, раздел 3),
//   интерфейс на настоящих сервисах — база + 7, интерфейс на заглушке API — база + 8.
const channel = process.env.PW_CHANNEL ?? "msedge";
const base = Number(process.env.HW_PORT_BASE ?? 8230);
const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const python = path.join(repoRoot, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

const bankUrl = `http://127.0.0.1:${base}`;
const agentUrl = `http://127.0.0.1:${base + 1}`;
// Банк Б — второй банк с другим форматом API (пункт 3.8): база + 2, как в CONTRACTS.md.
const bankBUrl = `http://127.0.0.1:${base + 2}`;
// Реестры для проверки получателя (пункт 4.1): база + 3.
const registryUrl = `http://127.0.0.1:${base + 3}`;
// Банк из ТЗ хакатона (имитация API организаторов): база + 4. С ним работает оболочка /tz (e2e/tz).
const bankTzUrl = `http://127.0.0.1:${base + 4}`;
const realWebPort = base + 7;
const mockWebPort = base + 8;

// Служебный ключ банка (Р-37): свой на каждый прогон; уходит только банку и тестам, нигде не печатается.
process.env.HW_BANK_SERVICE_KEY ||= randomBytes(24).toString("base64url");
// Пароли сотрудников сайта из e2e/site — случайные на прогон: их знают только сайт и исполнители этого прогона.
process.env.E2E_SITE_OPERATOR ||= randomBytes(12).toString("hex");
process.env.E2E_SITE_ADMIN ||= randomBytes(12).toString("hex");
process.env.E2E_BANK_URL = bankUrl;
process.env.E2E_BANK_B_URL = bankBUrl;

const dataDir = path.join(repoRoot, "data", "dev-web-e2e");
const services: Record<string, string> = {
  ...(process.env as Record<string, string>),
  PYTHONUTF8: "1",
  PYTHONIOENCODING: "utf-8",
  PYTHONPATH: repoRoot,
  HW_PORT_BASE: String(base),
  // Профиль роли — значит заглушка модели (Р-42): тесты не тратят деньги.
  HW_PROFILE: "dev-web",
  AGENT_LLM_PROVIDER: "stub",
  // Настоящий бот человека тестам не нужен: токен из .env сюда не попадает.
  HW_TELEGRAM_TOKEN: "",
  HW_DATA_DIR: dataDir,
  AGENT_DATA_DIR: path.join(dataDir, "agent"),
  HW_BANK_URL: bankUrl,
  HW_BANK_A_URL: bankUrl,
  AGENT_BANK_URL: bankUrl,
  HW_BANK_B_URL: bankBUrl,
  AGENT_BANK_B_URL: bankBUrl,
  HW_REGISTRY_URL: registryUrl,
  HW_BANK_TZ_URL: bankTzUrl,
  // Браузерные проверки оболочки написаны по набору организаторов: числа и номера документов — оттуда.
  HW_TZ_DATA_DIR: path.join(repoRoot, "work", "tz", "data"),
  HW_AGENT_URL: agentUrl,
  HW_WEB_URL: `http://127.0.0.1:${realWebPort}`,
  HW_BANK_SERVICE_KEY: process.env.HW_BANK_SERVICE_KEY,
};

// Сайт одним процессом (e2e/site) поднимает сервер сам: просят только его — остальные сервисы и сборки не нужны.
const asked = process.argv.flatMap((arg, i) => (arg === "--project" ? [process.argv[i + 1] ?? ""] : arg.startsWith("--project=") ? [arg.slice(10)] : []));
const onlySite = asked.length > 0 && asked.every((name) => name.startsWith("site-"));
// Оболочке банка из ТЗ нужны её банк, помощник (с реестрами для проверки получателя) и сборка интерфейса.
const onlyTz = asked.length > 0 && asked.every((name) => name.startsWith("tz-"));

const uvicorn = (module: string, port: number) => `"${python}" -m uvicorn ${module} --host 127.0.0.1 --port ${port} --no-access-log`;

const desktop = { viewport: { width: 1440, height: 900 } };
const mobile = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
// Р-52: каждый экран снимается и принимается на 1920, 1440 и 390 px.
const wide = { viewport: { width: 1920, height: 1080 } };
// Светлая тема с первой страницы: theme-init.js читает выбор из localStorage до отрисовки.
const lightTheme = (port: number) => ({
  cookies: [],
  origins: [{ origin: `http://127.0.0.1:${port}`, localStorage: [{ name: "veza.theme", value: "light" }] }],
});

function bankTzServer() {
  return {
    name: "bank-tz",
    command: uvicorn("apps.mockbank_tz.main:app", base + 4),
    cwd: repoRoot,
    env: services,
    url: `${bankTzUrl}/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: "ignore" as const,
    stderr: "pipe" as const,
  };
}

function agentServer() {
  return {
    name: "agent",
    command: uvicorn("apps.agent.main:app", base + 1),
    cwd: repoRoot,
    env: services,
    url: `${agentUrl}/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: "ignore" as const,
    stderr: "pipe" as const,
  };
}

function registryServer() {
  return {
    name: "registry",
    command: uvicorn("apps.registry.main:app", base + 3),
    cwd: repoRoot,
    env: services,
    url: `${registryUrl}/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: "ignore" as const,
    stderr: "pipe" as const,
  };
}

function webServer() {
  return {
    name: "web",
    command: `npm run build:e2e && npm run preview:e2e -- --port ${realWebPort} --strictPort`,
    // Пульт сбоев открыт: прокси просмотра подставляет служебный ключ в /bank/api/_service/* (Р-37).
    env: { ...(process.env as Record<string, string>), HW_PORT_BASE: String(base), HW_BANK_URL: bankUrl, HW_BANK_B_URL: bankBUrl, HW_BANK_TZ_URL: bankTzUrl, HW_AGENT_URL: agentUrl, HW_DEMO_CONSOLE: "1" },
    url: `http://127.0.0.1:${realWebPort}/`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: "ignore" as const,
    stderr: "pipe" as const,
  };
}

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    channel,
    locale: "ru-RU",
    timezoneId: "Europe/Minsk",
    trace: "off",
  },
  projects: [
    // На заглушке API: быстро и детерминированно, интерфейс без сервисов.
    { name: "desktop", testDir: "e2e/mock", use: { ...devices["Desktop Edge"], ...desktop, channel, baseURL: `http://127.0.0.1:${mockWebPort}` } },
    { name: "mobile", testDir: "e2e/mock", use: { ...mobile, channel, baseURL: `http://127.0.0.1:${mockWebPort}` } },
    { name: "wide", testDir: "e2e/mock", testMatch: "read.spec.ts", use: { ...devices["Desktop Edge"], ...wide, channel, baseURL: `http://127.0.0.1:${mockWebPort}` } },
    // Те же проверки в светлой теме (пункт 7.9: тесты зелёные в обеих темах): выбор темы лежит в localStorage.
    { name: "desktop-light", testDir: "e2e/mock", use: { ...devices["Desktop Edge"], ...desktop, channel, baseURL: `http://127.0.0.1:${mockWebPort}`, storageState: lightTheme(mockWebPort) } },
    { name: "mobile-light", testDir: "e2e/mock", use: { ...mobile, channel, baseURL: `http://127.0.0.1:${mockWebPort}`, storageState: lightTheme(mockWebPort) } },
    // На настоящих банке А и помощнике (BACKLOG 1.15).
    { name: "real-desktop", testDir: "e2e/real", use: { ...devices["Desktop Edge"], ...desktop, channel, baseURL: `http://127.0.0.1:${realWebPort}` } },
    { name: "real-mobile", testDir: "e2e/real", use: { ...mobile, channel, baseURL: `http://127.0.0.1:${realWebPort}` } },
    { name: "real-wide", testDir: "e2e/real", use: { ...devices["Desktop Edge"], ...wide, channel, baseURL: `http://127.0.0.1:${realWebPort}` } },
    // Публичная сборка, как на сервере: гость, кнопки под ответами, подпись, списки, печать (круг живых проверяющих 30.11).
    // Оболочка банка из ТЗ (e2e/tz): телефон 390 и 430, на имитации API организаторов. Каждая кнопка — живая или заглушка.
    { name: "tz-390", testDir: "e2e/tz", timeout: 240_000, use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, channel, baseURL: `http://127.0.0.1:${realWebPort}` } },
    { name: "tz-430", testDir: "e2e/tz", timeout: 240_000, use: { viewport: { width: 430, height: 932 }, isMobile: true, hasTouch: true, channel, baseURL: `http://127.0.0.1:${realWebPort}` } },
    { name: "site-desktop", testDir: "e2e/site", timeout: 90_000, use: { ...devices["Desktop Edge"], ...desktop, channel, actionTimeout: 15_000 } },
    { name: "site-mobile", testDir: "e2e/site", timeout: 90_000, use: { ...mobile, channel, actionTimeout: 15_000 } },
  ],
  webServer: onlySite ? [] : onlyTz ? [bankTzServer(), registryServer(), agentServer(), webServer()] : [
    bankTzServer(),
    {
      name: "bank-a",
      command: uvicorn("apps.mockbank.main:app", base),
      cwd: repoRoot,
      env: services,
      url: `${bankUrl}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      name: "bank-b",
      command: uvicorn("apps.mockbank_b.main:app", base + 2),
      cwd: repoRoot,
      env: services,
      url: `${bankBUrl}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    registryServer(),
    agentServer(),
    webServer(),
    {
      name: "web-mock",
      command: `npm run build:mock && npm run preview:mock -- --port ${mockWebPort} --strictPort`,
      url: `http://127.0.0.1:${mockWebPort}/`,
      reuseExistingServer: false,
      timeout: 180_000,
      stdout: "ignore",
      stderr: "pipe",
    },
  ],
});
