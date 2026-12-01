import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, isMobile, noProblems, test } from "./site";

// Вид v7 в ПУБЛИЧНОЙ сборке: шапка здесь выше на строку «учебный банк», входят гостем. Главная помещается и тут; снимки — рядом.
const dir = fileURLToPath(new URL("../../../../work/screens/v7/site/", import.meta.url));
const PHONE = [[390, 844], [360, 740], [390, 664], [430, 932]] as const;
const DESK = [[1440, 900], [1280, 800], [1366, 640]] as const;

for (const theme of ["dark", "light"] as const)
  test(`главная гостя, ${theme}: лист с кнопкой, край бумаг и строки — целиком над полем`, async ({ home: page, problems }, info) => {
    test.setTimeout(150_000);
    mkdirSync(dir, { recursive: true });
    await page.evaluate((t) => document.documentElement.setAttribute("data-theme", t), theme);
    await expect(page.locator(".home7-pile .ph__lead")).toBeVisible({ timeout: 20_000 });
    await expect(page.locator(".site-line").filter({ visible: true }), "строка «учебный банк» на месте").toHaveCount(1);
    // обёртка главной прозрачна: на столе лежат листы, а не цветная плита (имя класса однажды совпало со штриховкой графиков)
    expect(await page.locator(".home7").evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgba(0, 0, 0, 0)");
    for (const [width, height] of isMobile(info) ? PHONE : DESK) {
      await page.setViewportSize({ width, height });
      await page.waitForTimeout(500);
      await page.screenshot({ path: path.join(dir, `home-${width}x${height}-${theme}.png`) });
      const field = (await page.locator(".composer__box").last().boundingBox())!;
      const parts = isMobile(info) ? [".ph__go", ".p7-edge", ".ph__rows a[href='/bank']", ".ph__rows [data-row='spend'] .ph__row"] : [".ph__go", ".p7-edge"];
      for (const part of parts) {
        const el = page.locator(part).filter({ visible: true }).first();
        if (part === ".p7-edge" && !(await el.count())) continue; // больше бумаг нет
        const r = (await el.boundingBox())!;
        expect.soft(r.y + r.height, `${width}×${height}: ${part} — низ`).toBeLessThanOrEqual(isMobile(info) ? field.y + 1 : height);
        expect.soft(r.x + r.width, `${width}×${height}: ${part} — правый край`).toBeLessThanOrEqual(width);
      }
      if (!isMobile(info)) {
        const foot = (await page.locator(".side__foot").boundingBox())!;
        expect.soft(foot.y + foot.height, `${width}×${height}: профиль внизу колонки — целиком`).toBeLessThanOrEqual(height);
      }
      for (const edge of await page.locator(".p7-edge").all()) {
        const cut = await edge.evaluate((el) => el.scrollHeight - el.clientHeight);
        expect.soft(cut, `${width}×${height}: край бумаг не сплющен`).toBeLessThanOrEqual(1);
      }
      expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}: вбок`).toBeLessThanOrEqual(0);
    }
    noProblems(problems);
  });
