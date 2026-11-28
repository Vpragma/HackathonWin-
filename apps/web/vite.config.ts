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

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));

/** Браузер ходит только на свой адрес; префикс срезается при пересылке. */
function proxyTo(prefix: string, target: string) {
  return { [prefix]: { target, changeOrigin: false, rewrite: (p: string) => p.slice(prefix.length) || "/" } };
}

/**
 * CSP для сборки (в разработке Vite вставляет свои скрипты, там политики нет). Данные банка и текст модели
 * выводятся только как текст, а политика запрещает встроенные скрипты и стили и чужие адреса.
 */
function contentSecurityPolicy(): Plugin {
  const policy = [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
  ].join("; ");
  return {
    name: "hw-csp",
    apply: "build",
    transformIndexHtml: () => [{ tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: policy }, injectTo: "head-prepend" }],
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), contentSecurityPolicy()],
  define: {
    // "mock" — интерфейс работает на заглушке API по контракту, без банка и помощника.
    __API_MODE__: JSON.stringify(mode === "mock" ? "mock" : "http"),
    // Имя продукта и банка не выбраны: рабочие значения, настоящие задаются при запуске.
    __PRODUCT_NAME__: JSON.stringify(process.env.PRODUCT_NAME ?? "Помощник"),
    __BANK_NAME__: JSON.stringify(process.env.BANK_NAME ?? "Учебный банк"),
  },
  server: {
    host: "127.0.0.1",
    port: portBase + 5,
    strictPort: true,
    fs: { allow: [repoRoot] },
    proxy: {
      ...proxyTo("/bank/api", bankUrl),
      ...proxyTo("/agent/api", agentUrl),
      ...proxyTo("/bank-b/api", bankBUrl),
      ...proxyTo("/registry/api", registryUrl),
    },
  },
  preview: {
    host: "127.0.0.1",
    port: portBase + 6,
    strictPort: true,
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
