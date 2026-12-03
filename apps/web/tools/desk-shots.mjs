/** Снимки всех доступных разделов четырёх ролей на локальном стенде после seed_admin_demo.py. */
import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { strict as assert } from "node:assert";
const dir = fileURLToPath(new URL("../../../work/screens/admin/", import.meta.url));
const roles = {operator: ["Оператор", 2], analyst: ["Аналитик", 7], security: ["Офицер безопасности", 10], admin: ["Администратор", 14]};
const port = Number(process.argv[2] || 5173);
await mkdir(dir, {recursive:true});
const browser = await chromium.launch();
try {
  for (const [role,[label, count]] of Object.entries(roles)) {
    const page = await browser.newPage({viewport:{width:1440,height:940}});
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${port}/admin`);
    await page.getByRole("button",{name:new RegExp("Войти: "+label)}).click();
    const nav = page.locator(".adm-nav__item");
    await nav.first().waitFor();
    assert.equal(await nav.count(), count);
    for (let i=0; i<count; i++) {
      const button = nav.nth(i);
      const name = await button.locator("span").innerText();
      await button.click();
      await page.getByRole("heading",{name,exact:true,level:1}).waitFor();
      await page.locator(".adm-page").getByText("Загрузка…",{exact:true}).waitFor({state:"hidden"});
      await page.waitForTimeout(300);
      assert.doesNotMatch(await page.locator(".adm-page").innerText(),/\b(?:undefined|NaN)\b/);
      const key = new URL(page.url()).pathname.split("/").filter(Boolean).at(-1);
      await page.screenshot({path:`${dir}/${role}-${key}.png`});
    }
    assert.deepEqual(errors,[]);
    console.log(label,count);
    await page.close();
  }
} finally { await browser.close(); }
