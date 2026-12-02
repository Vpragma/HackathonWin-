import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Вид банка из ТЗ на настоящем телефоне (запись человека 02.12 11:15): на ширинах 360–430 ничего не прижато к краю, у
// документа нет горизонтальной прокрутки, нижнее меню — на всю ширину пятью равными долями, окно в приложение
// раскрывается и возвращается, «← К разговору» — в шапке раздела, при вводе меню прячется.

const HERE = fileURLToPath(new URL(".", import.meta.url));
const SHOTS = path.resolve(HERE, "../../../../work/screens/tz-app/v4");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };
const WIDTHS = [360, 375, 390, 393, 402, 414, 430];
const SCREENS = ["/tz", "/tz/documents", "/tz/create", "/tz/info", "/tz/assistant"];

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${BANK}/_service/reset`, { headers: KEY })).ok()).toBeTruthy();
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

async function shot(page: Page, name: string) {
  if (test.info().project.name !== "tz-390") return;
  mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(350);
  await page.screenshot({ path: path.join(SHOTS, name) });
}

/** Ничего не шире экрана: ни документ, ни рамка; меню — на всю ширину пятью равными долями. */
async function fits(page: Page, where: string) {
  const got = await page.evaluate(() => {
    const out: string[] = [];
    const root = document.documentElement;
    if (root.scrollWidth > root.clientWidth + 1) out.push(`документ шире экрана: ${root.scrollWidth} > ${root.clientWidth}`);
    const frame = document.querySelector<HTMLElement>(".tz-frame");
    const box = frame?.getBoundingClientRect();
    if (frame && box) {
      for (const el of frame.querySelectorAll<HTMLElement>("*")) {
        const r = el.getBoundingClientRect();
        if (!r.width || el.closest(".tz-ribbon, .tz-chips--scroll, .tz-track, [hidden]")) continue;
        if (r.right > box.right + 1 || r.left < box.left - 1) out.push(`за краем: ${el.tagName}.${String(el.className).slice(0, 40)}`);
      }
      const nav = frame.querySelector<HTMLElement>(".tz-nav");
      const links = nav ? [...nav.querySelectorAll<HTMLElement>("a")] : [];
      if (nav && links.length) {
        const n = nav.getBoundingClientRect();
        const w = links.map((a) => a.getBoundingClientRect().width);
        if (Math.max(...w) - Math.min(...w) > 1) out.push(`пункты меню разной ширины: ${w.map(Math.round).join(", ")}`);
        const first = links[0].getBoundingClientRect();
        const last = links[links.length - 1].getBoundingClientRect();
        if (first.left - n.left > 12 || n.right - last.right > 12) out.push(`меню не на всю ширину: слева ${Math.round(first.left - n.left)}, справа ${Math.round(n.right - last.right)}`);
      }
    }
    return out.slice(0, 6);
  });
  expect(got, where).toEqual([]);
}

test("ширины 360–430: без горизонтальной прокрутки, меню на всю ширину", async ({ page }) => {
  test.setTimeout(240_000);
  await login(page);
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 860 });
    for (const to of SCREENS) {
      await page.evaluate((where) => {
        window.history.pushState({}, "", where);
        window.dispatchEvent(new PopStateEvent("popstate"));
      }, to);
      await page.waitForTimeout(150);
      await fits(page, `${width} px, ${to}`);
    }
  }
});

test("ответ текстом → «Перейти в …» → «← К разговору» в шапке → обратно к кнопке; при вводе поле и меню на виду", async ({ page }) => {
  await page.setViewportSize({ width: 402, height: 874 });
  await login(page);
  await shot(page, "after-01-home.png");
  await page.getByRole("link", { name: "Помощник" }).click();
  const input = page.getByLabel("Сообщение помощнику");
  await input.fill("Найди платежи Бете");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
  const win = page.locator(".tz-msg--bot").last().getByRole("button", { name: /Перейти в документы/ });
  await expect(win).toBeVisible();
  await expect(page.locator(".tz-msg--bot").last().locator(".tz-win")).toHaveCount(0); // мини-окна нет (запись 11:45, п. 5)
  await fits(page, "ответ с переходом");
  await shot(page, "after-02-window.png");
  await win.click();
  const back = page.getByRole("button", { name: "К разговору" });
  await expect(back).toBeVisible();
  // в шапке раздела, а не плавающей кнопкой поверх экрана
  expect(await back.evaluate((el) => Boolean(el.closest("header, .tz-backbar")))).toBe(true);
  await shot(page, "after-03-opened.png");
  await back.click();
  await expect(win).toBeInViewport();
  await shot(page, "after-04-back.png");
  // клавиатура: приложение ужимается до видимой области, поле и меню остаются на виду (редизайн 76f0637 — нарочно,
  // слово человека 02.12 16:05; раньше меню пряталось)
  await input.focus();
  await expect(page.locator(".tz-app")).toHaveAttribute("data-typing", "1");
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
  await expect(input).toBeInViewport();
  await shot(page, "after-05-typing.png");
  await input.blur();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
});
