# apps/web — интерфейс банка с помощником

Владелец — `dev-web` (кроме `src/design/` — это `designer`). Карта экранов и что нужно от банка и помощника —
`work/proposals/web-screens.md`.

## Команды

Из `apps/web`, кэш npm — внутри проекта (`npm_config_cache=../../.cache/npm`), браузеры не скачиваем
(`PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`).

| Команда | Что делает |
|---|---|
| `npm install --no-audit --no-fund` | зависимости из `package.json` |
| `npm run dev` | сервер разработки на `HW_PORT_BASE + 5`; `/bank/api`, `/agent/api`, `/bank-b/api`, `/registry/api` проксируются на `HW_BANK_URL`, `HW_AGENT_URL`, `HW_BANK_B_URL`, `HW_REGISTRY_URL` |
| `npm run dev:mock` | то же на заглушке API, без банка и помощника |
| `npm run build` | проверка контрактов и типов (включая ключи текстов), сборка в `dist/` с CSP |
| `npm test` | модульные тесты (Vitest) |
| `npm run test:e2e` | браузерные тесты: Playwright через установленный Edge (`PW_CHANNEL=chrome` — Chrome), 1440 и 390 px. Сам поднимает и гасит банк А, помощника (заглушка модели), сборку на настоящих сервисах и сборку на заглушке API. `e2e/mock/` — заглушка (снимки в `work/screens/mock/`), `e2e/real/` — настоящие сервисы (снимки в `work/screens/stage-1/`), тест безопасности страницы — `e2e/real/security.spec.ts` (`@security`, отключать нельзя) |
| `npm run gen:contracts` | типы `src/contracts/*.ts` из `apps/common/schemas` после изменения контрактов |

## Устройство

- `src/contracts/` — типы из общих контрактов, руками не правятся.
- `src/api/` — клиенты банка и помощника; пути в одном месте; `mock/` — заглушка по контракту.
- `src/texts/` — тексты из `texts/ui.ru.json` и `texts/agent.ru.json`; ключ проверяется при сборке.
- `src/format/` — деньги из строк без арифметики, IBAN группами по четыре, даты по Минску.
- `src/styles/app.css` — раскладка только на токенах из `src/design/tokens.css`.
