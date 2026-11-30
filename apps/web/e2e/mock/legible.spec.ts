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
