import { expect, test } from "@playwright/test";
import { clipped, eachWindow, login, lowContrast, openScreen, SCREENS } from "../lib/legible";

// «Ничего не сливается» и «ничего не обрезано и не перекрыто» (запись человека 30.11.2026, пункт Б): каждая видимая
// надпись на каждом экране читается — контраст с настоящим фоном не ниже 4,5. Обе темы и обе ширины — проекты набора.
test("каждая надпись на каждом экране читается, ничего не обрезано и не перекрыто", async ({ page, baseURL }, info) => {
  test.setTimeout(420_000);
  const theme = info.project.name.endsWith("light") ? "light" : "dark";
  await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
  await page.goto(`${baseURL}/login?theme=${theme}`);
  await page.waitForTimeout(400);
  const found: string[] = [];
  for (const x of [...(await lowContrast(page)), ...(await clipped(page))]) found.push(`вход: ${x}`);
  await login(page, theme, baseURL!);
  for (const s of SCREENS) {
    if (!(await openScreen(page, s))) continue;
    const list = [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))];
    for (const x of list) found.push(`${s.name}: ${x}`);
  }
  expect(found, found.join("\n")).toEqual([]);
});

// Лица помощника (12.16): слова, приветствие и знак другого лица читаются так же.
for (const face of [1, 3]) {
  test(`лицо помощника ${face}: главная, разговор и страницы с его словами читаются, ничего не обрезано`, async ({ page, baseURL }, info) => {
    test.setTimeout(240_000);
    const theme = info.project.name.endsWith("light") ? "light" : "dark";
    await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
    await page.goto(`${baseURL}/login?theme=${theme}&face=${face}`);
    await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
    await page.waitForURL(/\/$/);
    await expect(page.locator("html")).toHaveAttribute("data-face", String(face));
    const found: string[] = [];
    for (const s of SCREENS.filter((x) => ["главная", "платежи", "аналитика", "платёж в разговоре", "похоже на обман"].includes(x.name))) {
      if (!(await openScreen(page, s))) continue;
      for (const x of [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))]) found.push(`${s.name}: ${x}`);
    }
    expect(found, found.join("\n")).toEqual([]);
  });
}
