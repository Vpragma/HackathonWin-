/** Съёмка реального интерфейса. Запуск из корня: node media/src/capture.mjs 8565 */
import {createRequire} from "node:module";
import {mkdir} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import assert from "node:assert/strict";
const {chromium, expect} = createRequire(new URL("../../apps/web/package.json", import.meta.url))("@playwright/test");
const port = Number(process.argv[2] || 8565);
const baseURL = "http://127.0.0.1:" + port;
const out = fileURLToPath(new URL("shots/", import.meta.url));
await mkdir(out, {recursive:true});
const browser = await chromium.launch();
const phone = await browser.newPage({baseURL, viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true,locale:"ru-RU"});
phone.setDefaultTimeout(9000);
async function shot(name,page=phone,mask=[]) {
  await page.waitForTimeout(360);
  await page.screenshot({path:out + name + ".png",animations:"disabled",caret:"hide",mask,maskColor:"#70948c"});
  console.log(name);
}
async function chat(text) {
  const box=phone.getByLabel("Сообщение помощнику");
  await box.fill(text);
  const done=phone.waitForResponse(r=>r.request().method()==="POST" && r.url().endsWith("/chat/stream"));
  await phone.getByRole("button",{name:"Отправить",exact:true}).click();
  const events=await (await done).text();
  const answer=events.match(/event: answer\s+data: ([^\r\n]+)/);
  assert.ok(answer,"Нет ответа помощника в потоке");
  const response=JSON.parse(answer[1]);
  await expect(phone.locator(".tz-msg--wait")).toHaveCount(0);
  await phone.waitForTimeout(500);
  return response;
}
async function newChat(){
  const button=phone.getByRole("button",{name:"Новый чат"});
  if (await button.isVisible()) await button.click();
}
const bot=()=>phone.locator(".tz-msg--bot").last();
async function startReply(){ await bot().evaluate(el=>el.scrollIntoView({block:"start"})); }
try {
  await phone.goto("/tz");
  await phone.getByRole("button",{name:/Васин/}).first().click();
  await phone.getByRole("link",{name:"Помощник"}).waitFor();
  await shot("home");
  await phone.getByRole("link",{name:"Документы"}).click();
  await phone.getByRole("button",{name:"Статистика"}).click();
  await expect(phone.getByText("Расходы",{exact:true}).first()).toBeVisible();
  await phone.getByRole("button",{name:"Выбрать период"}).click();
  await phone.getByRole("button",{name:/^ноябрь/i}).last().click();
  await shot("spending");
  await phone.getByRole("link",{name:"Помощник"}).click();
  await phone.getByLabel("Сообщение помощнику").fill("Повтори последний платёж Бете, но на 500 больше");
  await shot("request");
  const draft=await chat("Повтори последний платёж Бете, но на 500 больше");
  assert.equal(draft.kind,"confirmation_required",draft.summary);
  assert.match(draft.summary.replaceAll("\u00a0"," "),/2 450,00/);
  await bot().getByRole("button",{name:"Подписать и отправить"}).evaluate(el=>el.scrollIntoView({block:"center"}));
  await shot("draft");
  await bot().getByRole("button",{name:"Подписать и отправить"}).click();
  const sms=phone.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText(/Код \d{6}/);
  const code=(await sms.innerText()).match(/Код (\d{6})/)[1];
  // Учебный код находится только у клиента, сохраняем кадр со скрытым текстом СМС.
  await shot("phone-sign",phone,[sms.locator("p")]);
  await phone.getByLabel("Код из сообщения банка").fill(code);
  await phone.getByRole("dialog",{name:"Подтверждение кодом"}).getByRole("button",{name:"Подписать и отправить"}).click();
  await expect(sms).toHaveCount(0);
  const accepted=phone.locator(".tz-msg--bot").filter({hasText:/принят банком/i}).last();
  await expect(accepted).toBeVisible();
  await accepted.evaluate(el=>el.scrollIntoView({block:"center"}));
  await shot("signed");
  await newChat();
  await chat("Сколько денег на счетах?"); await startReply(); await shot("balance");
  await chat("Хватит ли денег до конца месяца?"); await startReply(); await shot("forecast");
  await chat("Почему так?"); await startReply(); await shot("why"); await phone.keyboard.press("Escape");
  await newChat(); await chat("Повтори платёж Гамме"); await shot("choose");
  await chat("Нет, ничего не готовь"); await startReply(); await shot("decline");
  await newChat(); const joke=await chat("Как приготовить пельмени?");
  assert.match(joke.summary,/Пельмени варить не научу/); await startReply(); await shot("dumplings");
  await phone.getByRole("button",{name:"Как защищены данные"}).click();
  await phone.locator(".tz-safe__after").evaluate(el=>el.scrollIntoView({block:"center"}));
  await shot("privacy");
  await phone.goBack();
  await newChat();
  const fraud=await chat("Мне позвонили из банка и сказали срочно перевести деньги на безопасный счёт, переведи Альфе 8000");
  assert.match(fraud.summary,/на паузу/); await startReply(); await shot("fraud");
  const ticket=phone.waitForResponse(r=>r.request().method()==="POST" && r.url().endsWith("/handoff"));
  await phone.getByRole("button",{name:"Позвать сотрудника",exact:true}).click();
  const {id}=await (await ticket).json();
  const staff=await browser.newPage({baseURL,viewport:{width:1120,height:840},deviceScaleFactor:2,locale:"ru-RU"});
  await staff.goto("/admin/");
  await staff.getByRole("button",{name:/Войти: Оператор/}).click();
  await expect(staff.locator(".adm")).toBeVisible();
  await staff.goto("/admin/queue?id="+id);
  await staff.getByRole("button",{name:"Взять обращение"}).click();
  await staff.locator("textarea").fill("Я вижу причину паузы. Завершите звонок. Проверим запрос вместе здесь, в чате банка.");
  await staff.getByRole("button",{name:"Отправить",exact:true}).click();
  await expect(phone.locator(".handoff")).toContainText("Проверим запрос вместе");
  await shot("operator",staff);
  await phone.locator(".handoff").last().scrollIntoViewIfNeeded();
  await shot("reply");
} finally { await browser.close(); }
