/// <reference types="vitest/config" />
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// Порты — по таблице work/proposals/run-and-ports.md: банк А — база, помощник — база + 1, банк Б — база + 2,
// реестры — база + 3, интерфейс — база + 5. Своя база dev-web — 8230. Порт 5173 — только для человека:
// его передаёт scripts/dev.py флагом --port.
const portBase = Number(process.env.HW_PORT_BASE ?? 8230);
const local = (offset: number) => `http://127.0.0.1:${portBase + offset}`;

const bankUrl = process.env.HW_BANK_URL ?? process.env.HW_BANK_A_URL ?? local(0);
const agentUrl = process.env.HW_AGENT_URL ?? local(1);
const bankBUrl = process.env.HW_BANK_B_URL ?? local(2);
const registryUrl = process.env.HW_REGISTRY_URL ?? local(3);
// Банк из ТЗ хакатона (имитация API организаторов): с ним работает оболочка /tz.
const bankTzUrl = process.env.HW_BANK_TZ_URL ?? local(4);

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));

/** Браузер ходит только на свой адрес; префикс срезается при пересылке. */
function proxyTo(prefix: string, target: string) {
  return { [prefix]: { target, changeOrigin: false, rewrite: (p: string) => p.slice(prefix.length) || "/" } };
}

/**
 * Пульт сбоев (Р-37): служебные точки банка /_service/* открыты, только когда запуск включил пульт
 * (HW_DEMO_CONSOLE=1) — тогда ключ подставляет прокси, а не интерфейс. Иначе — 404, и кнопки пульта нет.
 */
const demoConsole = process.env.HW_DEMO_CONSOLE === "1" && Boolean(process.env.HW_BANK_SERVICE_KEY);
function bankProxy(target: string, prefix = "/bank/api") {
  return {
    [prefix]: {
      target,
      changeOrigin: false,
      rewrite: (p: string) => p.slice(prefix.length) || "/",
      bypass: (req: { url?: string }) => (!demoConsole && (req.url ?? "").startsWith(`${prefix}/_service`) ? false : undefined),
      configure: (proxy: { on: (ev: "proxyReq", fn: (proxyReq: { setHeader: (k: string, v: string) => void }, req: { url?: string }) => void) => void }) => {
        proxy.on("proxyReq", (proxyReq, req) => {
          // К этому моменту Vite уже срезал префикс: путь банка — «/_service/…».
          if (demoConsole && (req.url ?? "").startsWith("/_service")) proxyReq.setHeader("X-Service-Key", process.env.HW_BANK_SERVICE_KEY ?? "");
        });
      },
    },
  };
}

/**
 * Выключатель помощника (BACKLOG 2.18): единственная служебная точка помощника, открытая пульту.
 * Остальные /_service/* помощника через интерфейс закрыты всегда.
 */
const AGENT_SWITCH = "/_service/assistant";
// правка журнала задним числом для показа целостности (docs/15, раздел 3) — тоже только с пультом
const AGENT_CONSOLE = new Set([AGENT_SWITCH, "/_service/journal/tamper", "/_service/journal/restore"]);
function agentProxy(target: string) {
  const pathOf = (url?: string) => (url ?? "").split("?")[0];
  return {
    "/agent/api": {
      target,
      changeOrigin: false,
      rewrite: (p: string) => p.slice("/agent/api".length) || "/",
      bypass: (req: { url?: string }) => {
        const path = pathOf(req.url);
        if (!path.startsWith("/agent/api/_service")) return undefined;
        return demoConsole && AGENT_CONSOLE.has(path.slice("/agent/api".length)) ? undefined : false;
      },
      configure: (proxy: { on: (ev: "proxyReq", fn: (proxyReq: { setHeader: (k: string, v: string) => void; removeHeader: (k: string) => void }, req: { url?: string }) => void) => void }) => {
        proxy.on("proxyReq", (proxyReq, req) => {
          proxyReq.removeHeader("X-Service-Key"); // ключ от браузера не принимается
          if (demoConsole && AGENT_CONSOLE.has(pathOf(req.url))) proxyReq.setHeader("X-Service-Key", process.env.HW_BANK_SERVICE_KEY ?? "");
        });
      },
    },
  };
}

/**
 * Content-Security-Policy (CONTRACTS.md, раздел 8; Р-27): данные банка и текст модели выводятся только текстом,
 * а политика запрещает встроенные скрипты и стили без метки и любые чужие адреса.
 * Сборка: политика в <meta> и заголовок у просмотра. Разработка: заголовок сервера Vite; свои встроенные
 * скрипты и стили Vite помечает nonce (html.cspNonce), поэтому unsafe-inline не нужен.
 */
const DEV_NONCE = "hw-dev"; // только сервер разработки: на одном компьютере, без внешних данных

function cspPolicy(opts: { nonce?: string; dev?: boolean } = {}): string {
  const nonce = opts.nonce ? ` 'nonce-${opts.nonce}'` : "";
  return [
    "default-src 'self'",
    `script-src 'self'${nonce}`,
    `style-src 'self'${nonce}`,
    // blob: — превью приложенного счёта и миниатюра в карточке: адрес создаёт наш код из файла человека
    "img-src 'self' data: blob:",
    "font-src 'self'",
    opts.dev ? "connect-src 'self' ws://127.0.0.1:* ws://localhost:*" : "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

function cspMeta(): Plugin {
  // В <meta> директива frame-ancestors не действует: её даёт заголовок сервера.
  const policy = cspPolicy().replace("; frame-ancestors 'none'", "");
  return {
    name: "hw-csp-meta",
    apply: "build",
    transformIndexHtml: () => [{ tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: policy }, injectTo: "head-prepend" }],
  };
}

export default defineConfig(({ mode, command }) => ({
  plugins: [react(), cspMeta()],
  html: command === "serve" ? { cspNonce: DEV_NONCE } : undefined,
  define: {
    // "mock" — интерфейс работает на заглушке API по контракту, без банка и помощника.
    __API_MODE__: JSON.stringify(mode === "mock" ? "mock" : "http"),
    // Имя продукта и банка не выбраны: рабочие значения, настоящие задаются при запуске.
    __PRODUCT_NAME__: JSON.stringify(process.env.PRODUCT_NAME ?? "Помощник"),
    __BANK_NAME__: JSON.stringify(process.env.BANK_NAME ?? "Банк Вежа"),
    __BANK_B_NAME__: JSON.stringify(process.env.BANK_B_NAME ?? "Банк Брама"),
  },
  server: {
    host: "127.0.0.1",
    port: portBase + 5,
    strictPort: true,
    headers: { "Content-Security-Policy": cspPolicy({ nonce: DEV_NONCE, dev: true }) },
    fs: { allow: [repoRoot] },
    proxy: {
      ...bankProxy(bankUrl),
      ...agentProxy(agentUrl),
      ...bankProxy(bankBUrl, "/bank-b/api"),
      ...proxyTo("/registry/api", registryUrl),
      ...proxyTo("/bank-tz/api", bankTzUrl),
    },
  },
  preview: {
    host: "127.0.0.1",
    port: portBase + 6,
    strictPort: true,
    headers: { "Content-Security-Policy": cspPolicy() },
  },
  build: {
    // Встроенные data:-ресурсы не нужны: всё отдаётся файлами, чтобы CSP оставалась строгой.
    assetsInlineLimit: 0,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
  },
}));
