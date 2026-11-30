import { expect, test } from "@playwright/test";

// Печать паспорта (круг живых проверяющих, А5; круг 2, п. 17): обычный паспорт — один лист, заведомо длинный — несколько, но
// любая буква не мельче 9 пунктов; без кнопок, значков, шагов помощника и разметки ISO; в обеих темах и с телефона.
for (const long of [false, true]) {
  test(`печать паспорта — ${long ? "длинный: листов больше, но не мельче" : "один лист"}`, async ({ page, baseURL }, info) => {
    const theme = info.project.name.endsWith("light") ? "light" : "dark";
    await page.goto(`${baseURL}/login?theme=${theme}`);
    await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
    await page.waitForURL(/\/$/);
    const go = (to: string) =>
      page.evaluate((url) => {
        window.history.pushState({}, "", url);
        window.dispatchEvent(new PopStateEvent("popstate"));
      }, to);
    await go("/documents");
    const href = await page.locator("a[href^='/documents/doc']").first().getAttribute("href");
    await go(`${href}/passport`);
    await expect(page.getByRole("heading", { level: 1, name: /^Паспорт/ })).toBeVisible();
    if (long) {
      await page.evaluate(() => {
        const row = document.querySelector(".passport__rows .passport__row")!;
        for (let i = 0; i < 40; i += 1) row.parentElement!.appendChild(row.cloneNode(true));
      });
    }
    const rows = await page.locator(".passport__row:not([data-print='no']):visible dt").count();
    const pdf = await page.pdf({ preferCSSPageSize: true, printBackground: false });
    const pages = (pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) ?? []).length;
    if (long) expect(pages).toBeGreaterThan(1);
    else expect(pages).toBe(1);
    expect(await page.evaluate(() => document.documentElement.dataset.sheet)).toBeUndefined();

    await page.emulateMedia({ media: "print" });
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));
    const seen = await page.evaluate(() => {
      const visible = (el: Element) => el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
      return {
        extra: Array.from(document.querySelectorAll(".side, .mtop, .tabs3, .askbar, button, svg")).filter(visible).length,
        rows: Array.from(document.querySelectorAll(".passport__row:not(.passport__row--trace) dt")).filter(visible).length,
        trace: document.querySelectorAll(".passport__row--trace").length,
        technical: Array.from(document.querySelectorAll(".passport__row[data-print='no'] dt")).filter(visible).length,
        smallest: Math.min(
          ...Array.from(document.querySelectorAll<HTMLElement>(".passport *"))
            .filter((el) => visible(el) && Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent!.trim()))
            .map((el) => parseFloat(getComputedStyle(el).fontSize) * (Number(document.querySelector<HTMLElement>(".passport")!.style.getPropertyValue("--sheet-zoom")) || 1)),
        ),
      };
    });
    expect(seen.extra).toBe(0);
    expect(seen.technical).toBe(0);
    expect(seen.smallest).toBeGreaterThanOrEqual(12); // 9 пунктов
    expect(seen.rows).toBe(rows - seen.trace);
  });
}
