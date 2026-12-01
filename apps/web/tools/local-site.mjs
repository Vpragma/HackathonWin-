// Местный сайт для снимков и записи показа (shoot-final.mjs, record-show.mjs): тот же один процесс `python -m apps.site`,
// что стоит на сервере (HW_PUBLIC, гости открыты), — как его поднимает `scripts/site_check.py --local`.
// Настоящая модель и бот не вызываются никогда: ключа и токена у этого процесса нет, отвечают встроенные правила.
// Пароли сотрудников — случайные на один запуск; их знает только этот процесс, нигде не печатаются и в кадр не попадают.
import { execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, statSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const webDir = fileURLToPath(new URL("..", import.meta.url));
export const repoRoot = path.resolve(webDir, "../..");
export const cacheDir = path.join(repoRoot, ".cache");
export const LIVE = process.env.FINAL_MODEL === "1";
export const outDir = process.env.FINAL_OUT ?? path.join(repoRoot, "work", "screens", "final");

// Где что на экране: по ролям, именам и признакам состояния, а не по классам оформления — вид меняется, имена остаются.
export const BANKS = { a: "Банк Вежа", b: "Банк Брама" };
export const on = {
  field: (page) => page.getByLabel("Сообщение помощнику").last(),
  send: (page) => page.getByRole("button", { name: "Отправить", exact: true }).last(),
  turns: (page) => page.locator("article[data-phase]"),
  answered: (turn) => turn.and(turn.page().locator("[data-phase='done']")),
  // карточка документа — та, где есть кнопка подписи; подписанная — та, где есть паспорт (внутри неё своя полоса пути)
  card: (page) => page.locator("[data-doc-status]").filter({ has: page.getByRole("button", { name: /^(Подписать|Отправить|Подтвердить)/ }) }).last(),
  sign: (page) => on.card(page).getByRole("button", { name: /^Подписать/ }).first(),
  code: (page) => on.card(page).getByLabel("Код из SMS"),
  signed: (page) => page.locator("[data-doc-status='SIGNED'], [data-doc-status='ACCEPTED'], [data-doc-status='EXECUTED']").filter({ has: page.getByRole("link", { name: /Паспорт/ }) }).last(),
  phone: (page) => page.getByRole("complementary", { name: "Телефон, демо" }),
  phoneHead: (page) => on.phone(page).getByRole("button", { name: /Телефон, демо/ }),
  phoneCode: (page) => on.phone(page).getByLabel(/^Код: /),
  // «стоп» антимошенника — тревога с кнопкой «Отменить …»
  stop: (page) => page.getByRole("alert").filter({ has: page.getByRole("button", { name: /^Отменить/ }) }).last(),
};

export const pause = (ms) => new Promise((done) => setTimeout(done, ms));

function pythonPath() {
  const tail = process.platform === "win32" ? "Scripts/python.exe" : "bin/python";
  // рабочая копия помощника лежит внутри общей папки: .venv — там
  const found = [process.env.HW_PYTHON, path.join(repoRoot, ".venv", tail), path.resolve(repoRoot, "../../..", ".venv", tail)].find((p) => p && existsSync(p));
  if (!found) throw new Error("нет .venv: py scripts\\setup.py");
  return found;
}

function newest(dir) {
  let latest = 0;
  for (const item of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, item.name);
    latest = Math.max(latest, item.isDirectory() ? newest(full) : statSync(full).mtimeMs);
  }
  return latest;
}

/** Готовая сборка экрана; нет или старее исходников — собирается здесь же. `mock` — сборка на заглушке API. */
export function ensureDist(mock = false) {
  const dir = path.join(webDir, mock ? "dist-mock" : "dist");
  const index = path.join(dir, "index.html");
  const sources = Math.max(newest(path.join(webDir, "src")), newest(path.join(repoRoot, "texts")));
  if (!existsSync(index) || statSync(index).mtimeMs < sources) {
    console.log(`Собираю экран${mock ? " на заглушке" : ""} (сборки нет или она старее исходников)…`);
    const mode = mock ? ["--mode", "mock", "--outDir", "dist-mock"] : [];
    execFileSync(process.execPath, [path.join(webDir, "node_modules/vite/bin/vite.js"), "build", ...mode], { cwd: webDir, stdio: "ignore", timeout: 900_000 });
  }
  return dir;
}

const free = (port) =>
  new Promise((done) => {
    const probe = net.createServer();
    probe.once("error", () => done(false));
    probe.listen(port, "127.0.0.1", () => probe.close(() => done(true)));
  });

/** Шесть свободных портов подряд: от HW_PORT_BASE, занято — выше 9300. Порты человека 8100–8103 и 5173 не трогаем. */
async function freeBase() {
  const asked = Number(process.env.HW_PORT_BASE ?? 0);
  const first = 9300 + Math.floor(Math.random() * 40) * 10;
  for (const b of [...(asked > 8103 ? [asked] : []), ...Array.from({ length: 40 }, (_, i) => first + i * 10)]) {
    const ports = await Promise.all([0, 1, 2, 3, 4, 5].map((i) => free(b + i)));
    if (ports.every(Boolean)) return b;
  }
  throw new Error("нет свободных портов");
}

async function answers(url) {
  try {
    return (await fetch(url)).ok;
  } catch {
    return false;
  }
}

// Тот же `python -m apps.site`, только ждёт свои службы не минуту, а десять: на занятом компьютере за минуту не успевают.
const LAUNCH = `
import sys
from apps.site import __main__ as site
ready = site.wait_ready
site.wait_ready = lambda ports, timeout_s=60.0: ready(ports, 600.0)
sys.exit(site.main())
`;

const ROLES = { admin: "st_admin", security: "st_security", operator: "st_operator", analyst: "st_analyst" };

/**
 * Поднять сайт. `url` — адрес; `staff(роль)` — пропуск сотрудника (вход по паролю идёт мимо экрана); `stop()` — погасить.
 * Процесс гаснет и сам: при ошибке, Ctrl+C и в конце скрипта.
 */
export async function startSite({ bankDelayMs = 300, guestsMax = 400 } = {}) {
  const dist = process.env.HW_SITE_DIST ?? ensureDist(); // HW_SITE_DIST — взять чужую готовую сборку
  const portBase = await freeBase();
  mkdirSync(cacheDir, { recursive: true });
  const data = mkdtempSync(path.join(cacheDir, "final-site-"));
  const logFile = path.join(cacheDir, "final-site.log");
  const url = `http://127.0.0.1:${portBase + 5}`;
  const secrets = Object.fromEntries(Object.keys(ROLES).map((role) => [role, randomBytes(12).toString("hex")]));
  const launch = () => {
    const log = openSync(logFile, "w");
    const child = spawn(pythonPath(), ["-c", LAUNCH], { cwd: repoRoot, stdio: ["ignore", log, log], env });
    closeSync(log);
    return child;
  };
  const env = {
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
    // настоящая модель — по FINAL_MODEL=1: ключ берёт сам сервис из своих настроек, сюда он не попадает; предел расхода — на съёмку
    ...(LIVE ? { AGENT_LLM_PROVIDER: "auto", AGENT_LLM_BUDGET_USD: "2" } : { AGENT_LLM_PROVIDER: "stub", AGENT_CLAUDE_API_KEY: "" }),
    HW_LIVE_LLM: "",
    HW_TELEGRAM_TOKEN: "",
    HW_TELEGRAM_BOT: "0",
    HW_PASSWORD_ADMIN: secrets.admin,
    HW_PASSWORD_SECURITY: secrets.security,
    HW_PASSWORD_OPERATOR: secrets.operator,
    HW_PASSWORD_ANALYST: secrets.analyst,
    // пределы частоты проверяет scripts/site_check.py; здесь десятки гостей подряд с одного адреса
    HW_GUEST_GAP_S: "0",
    HW_GUEST_MESSAGES: "1000",
    HW_GUESTS_MAX: String(guestsMax),
    HW_PUBLIC_RATE_PER_MIN: "5000",
    HW_PUBLIC_CHAT_PER_DAY: "50000",
    HW_PUBLIC_GUEST_LOGINS_PER_HOUR: "5000",
    HW_BANK_PROCESSING_DELAY_MS: String(bankDelayMs),
    // снимки и запись идут и на занятом компьютере: ответ «не уложился во время» на них не нужен
    AGENT_REQUEST_TIMEOUT_S: "240",
    AGENT_BANK_READ_TIMEOUT_S: "60",
    AGENT_BANK_WRITE_TIMEOUT_S: "90",
    AGENT_READ_DEADLINE_S: "60",
  };
  let child = launch();
  let stopped = false;
  const stop = () => {
    if (stopped) return;
    stopped = true;
    try {
      if (process.platform === "win32") execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
      else child.kill("SIGKILL");
    } catch {
      /* уже погас */
    }
  };
  process.once("exit", stop);
  for (const signal of ["SIGINT", "SIGTERM"]) process.once(signal, () => process.exit(1));
  const deadline = Date.now() + 900_000;
  let tries = 1;
  while (!(await answers(`${url}/healthz`))) {
    const gone = child.exitCode !== null;
    if (Date.now() > deadline || (gone && tries >= 3)) {
      stop();
      throw new Error(`сайт не поднялся (попыток ${tries}): ${logFile}`);
    }
    if (gone) {
      tries += 1;
      console.log(`сайт не успел подняться, попытка ${tries}`);
      child = launch();
    }
    await pause(400);
  }
  const post = async (where, body, token) => {
    const reply = await fetch(url + where, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body),
    });
    if (!reply.ok) throw new Error(`${where}: ${reply.status}`);
    return reply.json();
  };
  const staff = async (role) => (await post("/agent/api/v1/admin/login", { staff_id: ROLES[role], password: secrets[role] })).token;
  return { url, staff, post, stop };
}

/** Открыть пульт банка сотрудником: пропуск кладётся в страницу до её загрузки, пароля на экране нет. */
export async function openDesk(context, site, role, section = "overview", theme = "dark") {
  const token = await site.staff(role);
  const page = await context.newPage();
  await page.addInitScript((value) => sessionStorage.setItem("hw.staff.v1", value), token);
  await page.goto(`${site.url}/admin/${section}?theme=${theme}`, { waitUntil: "domcontentloaded", timeout: 180_000 });
  return page;
}

/** Первый запрос после запуска — самый долгий. Отдельный гость делает его до съёмки, на снимки и в запись он не попадает. */
export async function warmUp(browser, site) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: "ru-RU", reducedMotion: "reduce" });
  const page = await context.newPage();
  try {
    await enterGuest(page, site, "a", "dark");
    await goTo(page, "/assistant");
    await on.field(page).fill("Заплати Ковалёву 1 за аренду");
    await on.send(page).click();
    await on.answered(on.turns(page).first()).waitFor({ timeout: 120_000 });
  } catch {
    /* разогрев не удался — съёмка сама покажет, в чём дело */
  }
  await context.close();
}

/** Переход внутри приложения: пропуск гостя и разговор остаются. */
export async function goTo(page, to) {
  await page.evaluate((where) => {
    window.history.pushState({}, "", where);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
}

/** Выбрать банк и войти гостем. */
export async function enterGuest(page, site, bank = "a", theme = "dark") {
  await page.goto(`${site.url}/login?theme=${theme}`, { waitUntil: "domcontentloaded", timeout: 180_000 });
  const guest = page.getByRole("button", { name: /Попробовать как гость|Новый гость/ }).first();
  await guest.waitFor({ timeout: 40_000 });
  if (bank === "b") await pickBank(page, "b");
  await guest.click();
  await on.field(page).waitFor({ timeout: 40_000 });
}

/** Переключатель банка на экране входа. */
export async function pickBank(page, bank) {
  const button = page.getByRole("button", { name: BANKS[bank], exact: true });
  await button.waitFor({ timeout: 20_000 });
  await button.click();
  await page.getByRole("button", { name: BANKS[bank], exact: true, pressed: true }).waitFor({ timeout: 10_000 });
  await pause(300);
}
