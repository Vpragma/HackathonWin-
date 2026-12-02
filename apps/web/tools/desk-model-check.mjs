/** Проверка на отдельном локальном стенде: исходный режим — правила, в каталоге настроена локальная модель. */
import { chromium, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const port = Number(process.argv[2]);
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("Укажите порт учебного стенда");
const dir = fileURLToPath(new URL("../../../work/screens/admin/", import.meta.url));
await mkdir(dir, { recursive: true });
const browser = await chromium.launch();

async function login(role) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
  await page.goto(`http://127.0.0.1:${port}/admin`);
  await page.getByRole("button", { name: new RegExp("Войти: " + role) }).click();
  await page.locator(".adm-nav__item").first().waitFor();
  return page;
}

try {
  const admin = await login("Администратор");
  const security = await login("Офицер безопасности");
  await admin.locator(".adm-nav__item").filter({ hasText: /^Модель$/ }).click();
  const choice = (name) => admin.locator(".adm-models li").filter({ hasText: name });
  const selected = admin.locator('.adm-models li[data-on="true"]');
  await expect(selected).toContainText("Встроенные правила");

  for (const name of ["Локальная модель", "Встроенные правила"]) {
    await choice(name).getByRole("button", { name: "Поставить" }).click();
    await expect(selected).not.toContainText(name);
    await expect(admin.locator(".adm-pending")).toBeVisible();
    await expect(admin.locator(".adm-pending").getByRole("button", { name: "Подтвердить" })).toHaveCount(0);
    await security.reload();
    const pending = security.locator(".adm-pending");
    await expect(pending).toContainText(name);
    if (name === "Локальная модель") await security.screenshot({ path: path.join(dir, "model-pending.png") });
    await pending.getByRole("button", { name: "Подтвердить" }).click();
    await expect(pending).toHaveCount(0);
    await admin.reload();
    await expect(selected).toContainText(name);
    if (name === "Локальная модель") await admin.screenshot({ path: path.join(dir, "model-approved.png") });
  }
  console.log("Смена модели и возврат прошли с подтверждением другого сотрудника.");
} finally {
  await browser.close();
}
