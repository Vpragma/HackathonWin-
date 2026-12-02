import { expect, test, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { isMobile, resetBank } from "./bank";

// «Два банка — один помощник» на настоящих сервисах (docs/21, часть 2, п. 4): банк А и банк Б со своими данными и
// форматами, помощник один (встроенные правила, модель не вызывается). Всё, что видно на экране, сверяется с банками.
test.describe.configure({ timeout: 120_000 });

const repo = fileURLToPath(new URL("../../../../", import.meta.url));
const dir = path.join(repo, "work/screens/v5/d1/");
const bankBUrl = process.env.E2E_BANK_B_URL ?? "http://127.0.0.1:8232";
const serviceKey = process.env.HW_BANK_SERVICE_KEY ?? "";
const RENT = "Заплати 800 за аренду";

const side = (page: Page, name: string) => page.getByRole("region", { name, exact: true });

async function snap(page: Page, info: TestInfo, name: string): Promise<void> {
  mkdirSync(dir, { recursive: true });
  const device = isMobile(info) ? "390" : info.project.name.includes("wide") ? "1920" : "1440";
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(dir, `two-banks-real-${name}-${device}.png`) });
}

async function ask(page: Page, phrase: string): Promise<void> {
  await page.getByRole("button", { name: phrase, exact: true }).click();
  await expect(page.locator('.tb-side[aria-busy="true"]')).toHaveCount(0, { timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Показать" })).toBeEnabled({ timeout: 60_000 });
}

async function drafts(request: APIRequestContext, url: string): Promise<{ number: string; status: string; amount: string; title: string; fields: { purpose_code?: string | null } }[]> {
  const login = await (await request.post(`${url}/v1/auth/demo-login`, { data: { profile: "main" } })).json();
  const res = await request.get(`${url}/v1/documents?limit=100`, { headers: { Authorization: `Bearer ${login.access_token}` } });
  return ((await res.json()).items as { created_via: string; number: string; status: string; amount: string; title: string; fields: { purpose_code?: string | null } }[]).filter((d) => d.created_via === "agent" && d.amount === "800.00");
}

test.beforeEach(async ({ request }) => {
  await resetBank(request);
  const res = await request.post(`${bankBUrl}/_service/reset`, { headers: { "X-Service-Key": serviceKey }, data: {} });
  expect(res.ok(), `сброс банка Б: ${res.status()}`).toBeTruthy();
});

test("одна фраза → два ответа → два документа → настоящие запросы в двух форматах", async ({ page, request }, info) => {
  const bankA = process.env.E2E_BANK_URL ?? "http://127.0.0.1:8230";
  const [beforeA, beforeB] = [(await drafts(request, bankA)).length, (await drafts(request, bankBUrl)).length];
  const calls: string[] = [];
  page.on("request", (r) => calls.push(`${r.method()} ${new URL(r.url()).pathname}`));
  await page.goto("/two-banks");
  expect(calls.some((c) => /auth\//.test(c)), "до первой фразы входов нет").toBe(false);
  await ask(page, RENT);

  const a = side(page, "Банк Вежа");
  const b = side(page, "Банк Брама");
  const docA = a.getByRole("article", { name: /^Платёжное поручение № \d+$/ });
  const docB = b.getByRole("article", { name: /^Платёжная инструкция № \d{8}$/ });
  await expect(docA).toContainText("ИП Ковалёв");
  await expect(docA).toContainText("800,00 BYN, без комиссии");
  await expect(docB).toContainText("ИП Гурко Павел Андреевич");
  await expect(docB).toContainText("800,00 + комиссия 0,30 = 800,30 BYN");
  await expect(docB).toContainText("Код назначения 2305 Аренда");

  // запрос на создание документа — в формате своего банка
  await expect(a.locator(".tb-side__api")).toHaveText("/v1");
  await expect(b.locator(".tb-side__api")).toHaveText("/open-api/v2");
  await expect(a.locator('.tb-call[aria-pressed="true"]')).toContainText("/v1/documents");
  await expect(b.locator('.tb-call[aria-pressed="true"]')).toContainText("/open-api/v2/orders");
  await expect(a.locator(".tb-json").first()).toContainText('"amount": "800.00"');
  await expect(b.locator(".tb-json").first()).toContainText('"sum": {"units": 80000, "scale": 2}');
  await expect(b.locator(".tb-json").first()).toContainText('"purposeCode": "2305"');
  await expect(a.locator(".tb-json").last()).toContainText('"status": "DRAFT"');
  await expect(b.locator(".tb-json").last()).toContainText('"state": "DOC_NEW"');
  await snap(page, info, "rent");

  // в самих банках — ровно эти документы: номер и название на экране — из банка
  const inA = await drafts(request, bankA);
  const inB = await drafts(request, bankBUrl);
  expect(inA.length - beforeA).toBe(1);
  expect(inB.length - beforeB).toBe(1);
  const freshA = inA.find((d) => d.status === "DRAFT")!;
  const freshB = inB.find((d) => d.status === "DRAFT")!;
  await expect(docA).toHaveAttribute("aria-label", `${freshA.title} № ${freshA.number}`);
  await expect(docB).toHaveAttribute("aria-label", `${freshB.title} № ${freshB.number}`);
  expect(freshB.fields.purpose_code).toBe("2305");

  // подписи нет: ни кнопки, ни запроса к модулю подтверждения, ни «телефона»
  await expect(page.getByRole("button", { name: /подписать/i })).toHaveCount(0);
  expect(calls.filter((c) => /\/confirm\/|\/phone\/|signature/.test(c))).toEqual([]);
  // в запросах и ответах на экране нет ни пропусков, ни ключей
  expect(await page.locator("body").innerText()).not.toMatch(/Bearer\s+\S{8}|ac_[A-Za-z0-9_-]{16}|si_[A-Za-z0-9_-]{16}|ph_[A-Za-z0-9_-]{16}/);
  const stored = await page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));
  expect(stored).not.toMatch(/ac_|si_|ph_|token/);

  // ушли с экрана — вошедших нет, черновики отменены: экран убирает за собой
  const out = [page.waitForRequest((r) => r.url().includes("/bank/api/v1/auth/logout")), page.waitForRequest((r) => r.url().includes("/bank-b/api/v1/auth/logout"))];
  await page.getByRole("banner").getByRole("link", { name: /^(К помощнику|Назад)$/ }).filter({ visible: true }).click();
  await Promise.all(out);
  await expect.poll(async () => (await drafts(request, bankA)).find((d) => d.number === freshA.number)?.status).toBe("CANCELLED");
  await expect.poll(async () => (await drafts(request, bankBUrl)).find((d) => d.number === freshB.number)?.status).toBe("CANCELLED");
});

test("остаток, отсутствующий продукт и предел: ответы банков разные, числа — их", async ({ page }, info) => {
  await page.goto("/two-banks");
  const a = side(page, "Банк Вежа");
  const b = side(page, "Банк Брама");
  await ask(page, "Сколько денег на счёте");
  await expect(a).toContainText("4 870,40 BYN");
  await expect(b).toContainText("9 412,30 BYN");
  await expect(b.getByRole("button", { name: /\/open-api\/v2\/ledgers/ }).first()).toBeVisible();
  await ask(page, "Положи 1 000 на депозит");
  await expect(b).toContainText("В Банке Брама депозитов нет");
  await expect(b.getByRole("article")).toHaveCount(0);
  await snap(page, info, "missing");
  await ask(page, "Заплати 4 000 за аренду");
  await expect(b).toContainText(/3\s000,00/);
  await expect(b.getByRole("article")).toHaveCount(0);
  await expect(a.getByRole("article", { name: /Платёжное поручение/ })).toContainText("4 000,00 BYN");
});

test("таблица отличий — из ответов банков, строка итога — из файлов", async ({ page, request }, info) => {
  await page.goto("/two-banks");
  await page.getByRole("tab", { name: "Отличия" }).click();
  await expect(page.getByRole("row", { name: /^Депозиты/ }).getByRole("cell")).toHaveText(["есть", "нет"]);
  await expect(page.getByRole("row", { name: /^Овердрафт к счёту/ }).getByRole("cell")).toHaveText(["нет", "есть"]);

  // комиссия на экране равна тому, что сказал каждый банк
  const caps = async (url: string) => {
    const login = await (await request.post(`${url}/v1/auth/demo-login`, { data: { profile: "main" } })).json();
    return (await request.get(`${url}/v1/capabilities`, { headers: { Authorization: `Bearer ${login.access_token}` } })).json() as Promise<{ fees: { code: string; text: string }[] }>;
  };
  const fee = (c: { fees: { code: string; text: string }[] }) => c.fees.find((f) => f.code === "PAY_OTHER_BANK")!.text;
  const [capsA, capsB] = [await caps(process.env.E2E_BANK_URL ?? "http://127.0.0.1:8230"), await caps(bankBUrl)];
  expect(fee(capsA)).not.toBe(fee(capsB));
  const cells = await page.getByRole("row", { name: /^Платёж в другой банк/ }).getByRole("cell").allInnerTexts();
  expect(cells.map((x) => x.replace(/\s+/g, " "))).toEqual([fee(capsA), fee(capsB)].map((x) => x.replace(/\s+/g, " ")));

  // число строк переходника — непустые строки тех самых файлов: считаем их здесь сами
  const files = await page.locator('[data-group="files"] tbody tr').evaluateAll((rows) => rows.map((r) => [r.querySelector("th")!.textContent!, Number(r.querySelector("td")!.textContent)] as const));
  expect(files.length).toBeGreaterThan(0);
  let total = 0;
  for (const [file, lines] of files) {
    const counted = readFileSync(path.join(repo, file), "utf8").split(/\r?\n/).filter((x) => x.trim()).length;
    expect(lines, file).toBe(counted);
    total += counted;
  }
  await expect(page.locator(".tb-total")).toContainText(new RegExp(`${total}\\sстрок[аи]?\\sв\\s${files.length}\\sфайл`));
  await expect(page.locator(".tb-total")).toContainText("ядро помощника для него изменено на 0 строк");
  await snap(page, info, "diff");
});
