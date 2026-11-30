import { expect, test as base, type Locator, type Page, type TestInfo } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, statSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Публичная сборка так, как она стоит на сервере (docs/21): один процесс `python -m apps.site`, гости открыты, встроенные
// правила вместо модели. Сервер поднимает и гасит сам тест: свободные порты, свои данные, случайные пароли на этот запуск.
// Проверки — со слов живых проверяющих (work/human/2026-11-30-1830-testers-round1.md): что человек нажал и что увидел.

const webDir = fileURLToPath(new URL("../..", import.meta.url));
const repoRoot = path.resolve(webDir, "../..");
const cacheDir = path.join(repoRoot, ".cache");

function pythonPath(): string {
  const tail = process.platform === "win32" ? "Scripts/python.exe" : "bin/python";
  // рабочая копия помощника лежит внутри общей папки: .venv — там
  const found = [process.env.HW_PYTHON, path.join(repoRoot, ".venv", tail), path.resolve(repoRoot, "../../..", ".venv", tail)].find((p) => p && existsSync(p));
  if (!found) throw new Error("нет .venv: py scripts\\setup.py");
  return found;
}

function newest(dir: string): number {
  let latest = 0;
  for (const item of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, item.name);
    latest = Math.max(latest, item.isDirectory() ? newest(full) : statSync(full).mtimeMs);
  }
  return latest;
}

/** Готовая сборка; нет или старее исходников — собирается здесь же. HW_SITE_DIST — взять чужую готовую. */
function ensureDist(): string {
  const given = process.env.HW_SITE_DIST;
  if (given) return given;
  const index = path.join(webDir, "dist", "index.html");
  const sources = Math.max(newest(path.join(webDir, "src")), newest(path.join(repoRoot, "texts")));
  if (!existsSync(index) || statSync(index).mtimeMs < sources) {
    execFileSync(process.execPath, [path.join(webDir, "node_modules/vite/bin/vite.js"), "build"], { cwd: webDir, stdio: "ignore", timeout: 600_000 });
  }
  return path.join(webDir, "dist");
}

const free = (port: number) =>
  new Promise<boolean>((done) => {
    const probe = net.createServer();
    probe.once("error", () => done(false));
    probe.listen(port, "127.0.0.1", () => probe.close(() => done(true)));
  });

/** Шесть свободных портов подряд; порты человека 8100–8103 и 5173 не трогаем. */
async function freeBase(): Promise<number> {
  const first = 9300 + Math.floor(Math.random() * 40) * 10;
  for (let b = first; b < first + 400; b += 10) {
    const ports = await Promise.all([0, 1, 2, 3, 4, 5].map((i) => free(b + i)));
    if (ports.every(Boolean)) return b;
  }
  throw new Error("нет свободных портов");
}

export interface Site {
  url: string;
  operator: string;
  admin: string;
}

async function waitFor(url: string, proc: ChildProcess): Promise<void> {
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    if (proc.exitCode !== null) throw new Error(`сайт не поднялся, код ${proc.exitCode}: .cache/site-e2e.log`);
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      /* ещё не слушает */
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error("сайт не ответил за две минуты: .cache/site-e2e.log");
}

export const test = base.extend<{ problems: string[]; home: Page }, { site: Site }>({
  site: [
    async ({}, use) => {
      const dist = ensureDist();
      const portBase = await freeBase();
      mkdirSync(cacheDir, { recursive: true });
      const data = mkdtempSync(path.join(cacheDir, "site-e2e-"));
      const log = openSync(path.join(cacheDir, "site-e2e.log"), "w");
      const url = `http://127.0.0.1:${portBase + 5}`;
      const site: Site = { url, operator: randomBytes(12).toString("hex"), admin: randomBytes(12).toString("hex") };
      const proc = spawn(pythonPath(), ["-m", "apps.site"], {
        cwd: repoRoot,
        stdio: ["ignore", log, log],
        env: {
          ...process.env,
          PYTHONUTF8: "1",
          PYTHONPATH: repoRoot,
          PORT: String(portBase + 5),
          HW_PORT_BASE: String(portBase),
          HW_DATA_DIR: data,
          HW_WEB_DIST: dist,
          HW_WEB_URL: url,
          HW_PUBLIC: "1",
          HW_PROFILE: "public",
          HW_GUESTS_OPEN: "1",
          // настоящая модель и бот не вызываются никогда: ключа и токена у этого процесса нет
          AGENT_LLM_PROVIDER: "stub",
          AGENT_CLAUDE_API_KEY: "",
          HW_TELEGRAM_TOKEN: "",
          HW_TELEGRAM_BOT: "0",
          HW_PASSWORD_OPERATOR: site.operator,
          HW_PASSWORD_ADMIN: site.admin,
          // пределы частоты проверяет scripts/site_check.py; здесь десятки гостей подряд с одного адреса
          HW_GUEST_GAP_S: "0",
          HW_GUEST_MESSAGES: "1000",
          HW_GUESTS_MAX: "500",
          HW_PUBLIC_RATE_PER_MIN: "5000",
          HW_PUBLIC_CHAT_PER_DAY: "50000",
          HW_PUBLIC_GUEST_LOGINS_PER_HOUR: "5000",
          HW_BANK_PROCESSING_DELAY_MS: "300",
        },
      });
      try {
        await waitFor(`${url}/healthz`, proc);
        await use(site);
      } finally {
        if (process.platform === "win32" && proc.pid) {
          try {
            execFileSync("taskkill", ["/PID", String(proc.pid), "/T", "/F"], { stdio: "ignore" });
          } catch {
            /* уже погас */
          }
        } else proc.kill("SIGKILL");
        closeSync(log);
      }
    },
    { scope: "worker", timeout: 900_000 },
  ],

  /** Ошибки страницы за тест: исключения, консоль, ответы с ошибкой. */
  problems: async ({}, use) => {
    await use([]);
  },

  /** Гость вошёл, разговор пуст. */
  home: async ({ page, site, problems }, use) => {
    page.on("pageerror", (e) => problems.push(`исключение: ${e.message}`));
    page.on("console", (m) => m.type() === "error" && problems.push(`консоль: ${m.text()}`));
    page.on("response", (r) => {
      if (r.status() >= 400) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
    });
    await page.goto(site.url);
    await page.getByRole("button", { name: "Попробовать как гость" }).click();
    await expect(page.getByLabel("Сообщение помощнику").last()).toBeVisible({ timeout: 30_000 });
    await use(page);
  },
});

export { expect };

export const isMobile = (info: TestInfo) => info.project.name.includes("mobile");

/** Переход внутри приложения по адресу: пропуск гостя и разговор остаются. */
export async function goTo(page: Page, to: string): Promise<void> {
  await page.evaluate((where) => {
    window.history.pushState({}, "", where);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
}

export const turns = (page: Page): Locator => page.locator("article.turn");

export async function openChat(page: Page): Promise<void> {
  const input = page.getByLabel("Сообщение помощнику").last();
  if (!(await input.isVisible())) await goTo(page, "/assistant");
  await expect(input).toBeVisible({ timeout: 15_000 });
}

/** Итог новой реплики: последняя реплика перестала «работать». */
export async function settled(page: Page, before: number): Promise<Locator> {
  const turn = turns(page).nth(before);
  await expect(turn, "на нажатие или фразу пришёл ответ").toHaveAttribute("data-phase", "done", { timeout: 40_000 });
  return turn;
}

export async function ask(page: Page, text: string): Promise<Locator> {
  await openChat(page);
  const before = await turns(page).count();
  await page.getByLabel("Сообщение помощнику").last().fill(text);
  await page.locator(".composer__send").last().click();
  return settled(page, before);
}

/** Слова ответа помощника: без реплики человека, кнопок оценки и подсказок под ответом. */
export async function said(turn: Locator): Promise<string> {
  return (await turn.locator(".turn__body").innerText()).replace(/[  ]/g, " ").trim();
}

/** Нажать кнопку в ответе. Вернёт новую реплику; null — кнопка ничего не отправила. */
export async function press(page: Page, button: Locator, sends = true): Promise<Locator | null> {
  const before = await turns(page).count();
  await button.scrollIntoViewIfNeeded();
  await button.click();
  if (sends) return settled(page, before);
  await page.waitForTimeout(900);
  return (await turns(page).count()) > before ? turns(page).nth(before) : null;
}

// Чем ответ быть не может, если человек нажал готовую кнопку помощника.
const NONSENSE: [RegExp, string][] = [
  [/Сообщение пустое или слишком длинное/, "«Сообщение пустое или слишком длинное»"],
  [/Запрос не выполнен из-за сбоя/, "«сбой в помощнике»"],
  [/Я помогаю с делами в банке/, "общая справка вместо дела"],
  [/Ничего не нашёл по этому запросу/, "«Ничего не нашёл по этому запросу»"],
  [/Не нашёл контрагента по запросу/, "фраза принята за поиск контрагента"],
  [/Я спросил дважды/, "«Я спросил дважды» — человек отвечал"],
  [/\{[a-z_][a-z0-9_]*\}/i, "незаполненная подстановка"],
];

/** Ответ осмысленный: не карточка ошибки «не понял», не пусто, без служебных следов. */
export async function expectSense(turn: Locator, what: string): Promise<string> {
  const text = await said(turn);
  expect.soft(text.length, `${what}: ответ пустой`).toBeGreaterThan(8);
  for (const [rx, why] of NONSENSE) expect.soft(rx.test(text), `${what}: ${why}. Ответ: ${text.slice(0, 160)}`).toBe(false);
  return text;
}

export const option = (scope: Locator | Page, name: string | RegExp): Locator => scope.getByRole("button", { name }).first();

/** Код из окна «телефон»: на телефоне окно потом сворачивается, как сделал бы человек. */
export async function readCode(page: Page, info: TestInfo): Promise<string> {
  const code = page.locator(".phone__code").last();
  await expect(code).toBeVisible({ timeout: 20_000 });
  const digits = ((await code.textContent()) ?? "").replace(/\D/g, "");
  if (isMobile(info)) {
    const fold = page.getByRole("complementary", { name: "Телефон, демо" }).getByRole("button", { name: /Телефон, демо/ });
    if (await fold.isVisible()) await fold.click();
  }
  return digits;
}

/** Подписать документ карточки: кодом из «телефона» — или кнопкой, если банк кода не просит. */
export async function sign(page: Page, info: TestInfo, card: Locator): Promise<void> {
  await card.scrollIntoViewIfNeeded();
  const main = card.getByRole("button", { name: /^(Подписать|Отправить|Заблокировать|Подтвердить)/ }).first();
  await main.click();
  const field = card.getByLabel("Код из SMS");
  const done = card.page().locator(".sign-card--done");
  await expect(field.or(done).first()).toBeVisible({ timeout: 20_000 });
  if (await field.isVisible()) {
    await field.fill(await readCode(page, info));
    await card.getByRole("button", { name: /^(Подписать|Отправить)/ }).first().click();
  }
}

/** В конце теста: ошибок страницы не было. Отказ банка на неверный код и похожее — ожидаемые, их называют явно. */
export function noProblems(problems: string[], allowed: RegExp[] = []): void {
  const left = problems.filter((p) => !allowed.some((rx) => rx.test(p)) && !/Failed to load resource/.test(p));
  expect.soft([...new Set(left)], "ошибок в консоли и ответов с ошибкой нет").toEqual([]);
}

/** Надпись помещается в кнопку: не вылезает за края и не наезжает на соседа. */
export async function expectFits(button: Locator, what: string): Promise<void> {
  const over = await button.evaluate((el) => ({ w: el.scrollWidth - el.clientWidth, h: el.scrollHeight - el.clientHeight }));
  expect.soft(over.w, `${what}: надпись шире кнопки на ${over.w} px`).toBeLessThanOrEqual(1);
  expect.soft(over.h, `${what}: надпись выше кнопки на ${over.h} px`).toBeLessThanOrEqual(1);
}
