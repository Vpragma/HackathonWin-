import { expect, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";

// Служебный доступ к настоящему банку А для подготовки данных: сброс, набор атак, фикстуры.
// Ключ и адрес кладёт playwright.config.ts; в интерфейс они не попадают.
export const bankUrl = process.env.E2E_BANK_URL ?? "http://127.0.0.1:8230";
const serviceKey = process.env.HW_BANK_SERVICE_KEY ?? "";

export async function resetBank(request: APIRequestContext, overlay?: "attacks"): Promise<void> {
  const res = await request.post(`${bankUrl}/_service/reset`, {
    headers: { "X-Service-Key": serviceKey },
    data: overlay ? { overlay } : {},
  });
  expect(res.ok(), `сброс банка: ${res.status()}`).toBeTruthy();
}

export async function loadFixtures(request: APIRequestContext, payload: Record<string, unknown>): Promise<void> {
  const res = await request.post(`${bankUrl}/_service/fixtures`, { headers: { "X-Service-Key": serviceKey }, data: payload });
  expect(res.ok(), `фикстуры: ${res.status()} ${await res.text()}`).toBeTruthy();
}

export async function bankLabels(request: APIRequestContext): Promise<Record<string, string>> {
  const res = await request.get(`${bankUrl}/_service/labels`, { headers: { "X-Service-Key": serviceKey } });
  expect(res.ok()).toBeTruthy();
  const body = await res.json();
  return (body.labels ?? body) as Record<string, string>;
}

/** Пропуск «чтение и черновики» демо-ИП — для подготовки данных через обычный API банка. */
export async function demoAccess(request: APIRequestContext, profile: "main" | "second" = "main"): Promise<string> {
  const res = await request.post(`${bankUrl}/v1/auth/demo-login`, { data: { profile } });
  expect(res.ok()).toBeTruthy();
  return (await res.json()).access_token as string;
}

// ---------- Снимки ----------

const stage = process.env.SCREENS_STAGE ?? "stage-1";
const screensDir = fileURLToPath(new URL(`../../../../work/screens/${stage}/`, import.meta.url));

/** Снимок по размеру окна: 1440 × 900 или 390 × 844. */
export async function snap(page: Page, info: TestInfo, name: string): Promise<void> {
  const device = info.project.name.includes("mobile") ? "mobile" : info.project.name.includes("wide") ? "1920" : "desktop";
  await page.screenshot({ path: path.join(screensDir, `${name}-${device}.png`) });
}

export const isMobile = (info: TestInfo) => info.project.name.includes("mobile");

export async function login(page: Page, info: TestInfo, profile: "main" | "second" = "main"): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: profile === "main" ? "Войти как демо-ИП" : "Войти как другой демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Выйти" })).toBeVisible();
  await expect(page.getByLabel("Сообщение помощнику")).toBeVisible();
}

/** На 390 — вкладка «Счета»: колонка банка (счета, ждущие подписи, последние операции). */
export async function openBank(page: Page, info: TestInfo): Promise<void> {
  if (isMobile(info)) await page.getByRole("button", { name: "Счета", exact: true }).click();
}

export async function openAssistant(page: Page, info: TestInfo): Promise<void> {
  if (isMobile(info)) await page.getByRole("button", { name: "Помощник", exact: true }).click();
}

/** Реплика в чат и ожидание итога (последняя реплика перестала «работать»). */
export async function ask(page: Page, text: string): Promise<void> {
  const before = await page.locator("article.turn").count();
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить" }).click();
  const turn = page.locator("article.turn").nth(before);
  await expect(turn).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
}
