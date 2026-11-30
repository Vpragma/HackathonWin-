import { expect, test } from "@playwright/test";

// Печать паспорта (круг живых проверяющих, А5): один лист, всё содержимое, без кнопок, значков и колонок — обычный
// паспорт и заведомо длинный, в обеих темах и с телефона.
for (const long of [false, true]) {
  test(`печать паспорта — один лист${long ? ", даже когда содержимого много" : ""}`, async ({ page, baseURL }, info) => {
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
    const rows = await page.locator(".passport__row:visible dt").count();
    const pdf = await page.pdf({ preferCSSPageSize: true, printBackground: false });
    expect((pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) ?? []).length).toBe(1);
    expect(await page.evaluate(() => document.documentElement.dataset.sheet)).toBeUndefined();

    await page.emulateMedia({ media: "print" });
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));
    const seen = await page.evaluate(() => {
      const visible = (el: Element) => el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
      return {
        extra: Array.from(document.querySelectorAll(".side, .mtop, .tabs3, .askbar, button, svg")).filter(visible).length,
        rows: Array.from(document.querySelectorAll(".passport__row:not(.passport__row--trace) dt")).filter(visible).length,
        trace: document.querySelectorAll(".passport__row--trace").length,
      };
    });
    expect(seen.extra).toBe(0);
    expect(seen.rows).toBe(rows - seen.trace);
  });
}
