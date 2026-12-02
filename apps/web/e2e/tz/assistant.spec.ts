import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Помощник в оболочке банка из ТЗ (work/HUMAN.md, запись 01.12 15:15, пункт 1; work/tz/app/video/INDEX.md, раздел 3).
// Вкладка «Помощник» в нижнем меню открывает настоящего помощника: шаги видны сразу, варианты — кнопками, «Почему ты так решил?»,
// из ответа — к документу, подпись — тем же листом с кодом, что в форме; запросы помощника — в «Журнале действий».
// Модель в прогоне — встроенные правила: денег проверка не тратит.

const MAIN = "Васин";
const HERE = fileURLToPath(new URL(".", import.meta.url));
const SHOTS = path.resolve(HERE, "../../../../work/screens/tz-app");
const INVOICE = path.resolve(HERE, "../../../../demo/invoices/01-schet-lakkraska.pdf");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };

test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: KEY });
  expect(res.ok(), "банк из ТЗ сброшен к исходным данным").toBeTruthy();
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: new RegExp(MAIN) }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

async function openChat(page: Page) {
  await page.getByRole("link", { name: "Помощник" }).click();
  await expect(page.getByRole("region", { name: "Помощник" })).toBeVisible();
}

async function say(page: Page, text: string) {
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
}

const lastBot = (page: Page) => page.locator(".tz-msg--bot").last();

async function noOverflow(page: Page, where: string) {
  const wide = await page.evaluate(() => {
    const frame = document.querySelector(".tz-frame");
    if (!frame) return ["нет .tz-frame"];
    const box = frame.getBoundingClientRect();
    return [...frame.querySelectorAll<HTMLElement>(".tz-chat *")]
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && (r.right > box.right + 1 || r.left < box.left - 1);
      })
      .slice(0, 5)
      .map((el) => `${el.tagName}.${el.className}`);
  });
  expect(wide, `${where}: что-то шире экрана`).toEqual([]);
}

async function shot(page: Page, name: string) {
  if (test.info().project.name !== "tz-390") return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, name) });
}

test("остаток: шаги видны сразу, строка о модели, «Почему ты так решил?», журнал знает помощника", async ({ page }) => {
  await login(page);
  await openChat(page);
  await expect(page.getByRole("button", { name: /^Модель:/ })).toHaveCount(0); // чипа модели нет (запись 11:15)
  await page.getByRole("button", { name: "Сколько у меня денег?" }).click();
  await expect(lastBot(page)).toContainText("44 780,00");
  await expect(lastBot(page).locator(".tz-did summary")).toContainText("Что я сделал");
  await expect(lastBot(page).getByRole("button", { name: "Перейти к счетам" })).toBeVisible(); // ответ текстом и переход (запись 11:45, п. 5)
  await expect(lastBot(page)).toContainText("Счёт …0010"); // остаток по каждому счёту — текстом
  await expect(lastBot(page)).not.toContainText("Просьбу разобрал"); // кто разобрал — в «Почему», а не под каждым ответом
  await noOverflow(page, "ответ про остаток");
  await shot(page, "12-assistant-money.png");
  await page.getByRole("button", { name: "Почему ты так решил?" }).click();
  const why = page.getByRole("dialog", { name: "Почему я так решил" });
  await expect(why).toContainText("Как я решал");
  await expect(why).toContainText("Что предположил и чего нет в данных");
  await expect(why).toContainText("Остаток по счёту · 200");
  await shot(page, "13-assistant-why.png");
  await why.getByRole("button", { name: "Закрыть" }).click();
  // журнал действий: запросы помощника помечены
  await page.getByRole("region", { name: "Помощник" }).getByRole("button", { name: "Журнал действий" }).click();
  await expect(page.getByRole("heading", { name: "Журнал действий" })).toBeVisible();
  await expect(page.locator(".tz-log__who").first()).toHaveText("Помощник");
  await shot(page, "14-actions-assistant.png");
  // разговор не теряется, пока человек ходит по приложению
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("link", { name: "Главная" }).click();
  await openChat(page);
  await expect(page.locator(".tz-msg--bot").first()).toContainText("44 780,00");
});

test("поиск: уточнение кнопками → платёж найден → «Показать документ»; список → «Показать в документах»", async ({ page }) => {
  await login(page);
  await openChat(page);
  await say(page, "Найди последний платёж поставщику");
  await expect(lastBot(page)).toContainText("Уточните контрагента");
  await expect(lastBot(page).locator(".tz-chip")).toHaveCount(3);
  await shot(page, "15-assistant-options.png");
  await lastBot(page).getByRole("button", { name: "ООО Альфа" }).click();
  await expect(lastBot(page)).toContainText("Последний платёж ООО Альфа: № 20095193");
  // строка «Источник» под найденным не повторяется: найденное показано строками документов (Assistant.tsx, bubble)
  await noOverflow(page, "найденный платёж");
  // новая просьба целиком вместо ответа на вопрос — не «последний вариант из списка»
  await say(page, "Покажи платежи Альфе");
  const many = lastBot(page).getByRole("button", { name: /Перейти в документы · \d+/ });
  await expect(many).toBeVisible();
  await many.click();
  await expect(page.getByRole("heading", { name: "Статусы документов" })).toBeVisible();
  const screen = page.locator(".tz-docs");
  await expect(screen.locator(".tz-found")).toContainText("Нашёл помощник");
  await expect(screen.locator(".tz-doc").first()).toBeVisible();
  const shown = await screen.locator(".tz-doc").count();
  expect(shown).toBeGreaterThan(1);
  await page.getByRole("button", { name: "Показать все" }).click();
  await expect.poll(() => screen.locator(".tz-doc").count()).toBeGreaterThan(shown);
  // один найденный документ открывается сразу карточкой
  await page.getByRole("button", { name: "К разговору" }).click();
  await say(page, "Найди последний платёж Альфе");
  await lastBot(page).getByRole("button", { name: "Открыть платёж № 20095193" }).click();
  await expect(page.getByRole("heading", { name: "Документ № 20095193" })).toBeVisible();
});

test("платёж: черновик помощника → в документах и в форме → подпись кодом из чата → принят банком", async ({ page }) => {
  await login(page);
  await openChat(page);
  await say(page, "Повтори последний платёж Бете");
  const card = lastBot(page);
  await expect(card).toContainText("Черновик платежа подготовлен. Подтвердите отправку.");
  await expect(card).toContainText("1 950,00");
  await expect(card.locator(".tz-did li")).not.toHaveCount(0);
  await expect(card.getByRole("button", { name: /Открыть платёж № \d+/ })).toBeVisible(); // переход в форму на последнем шаге
  await expect(card.locator(".tz-fold summary").filter({ hasText: "Проверено:" })).toBeVisible();
  await noOverflow(page, "черновик в чате");
  await shot(page, "16-assistant-draft.png");
  const number = /Платёж №\s?(\d+)/.exec(await card.innerText())?.[1] ?? ""; // номер — в полном тексте ответа (запись 11:45, п. 5)
  expect(number).not.toBe("");

  // кнопка раскрывает форму на последнем шаге; документ помощника — в «Документах», на подписи
  await card.getByRole("button", { name: /Открыть платёж № \d+/ }).click();
  await expect(page.getByRole("heading", { name: "Проверьте документ" })).toBeVisible();
  // переход внутри приложения: разговор остаётся
  await page.evaluate((to) => {
    window.history.pushState({}, "", to);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, `/tz/documents/${number}`);
  await expect(page.getByRole("heading", { name: `Документ № ${number}` })).toBeVisible();
  await expect(page.locator(".tz-doccard .tz-status--ready")).toBeVisible();
  // раздел открыт из разговора: в шапке «← К разговору» вместо «Назад» (запись 11:15)
  await page.getByRole("button", { name: /^(Назад|К разговору)$/ }).first().click();
  await page.getByRole("link", { name: "Главная" }).click();

  // тот же документ — в форме по шагам, уже заполненный
  await openChat(page);
  await lastBot(page).getByRole("button", { name: "Изменить" }).click();
  await expect(page.getByRole("heading", { name: /Платежное поручение/ })).toBeVisible();
  await expect(page.getByText("ООО Бета").first()).toBeVisible();
  await shot(page, "17-assistant-form.png");
  await page.goBack();

  // подпись — тем же листом с кодом; неверный код не проходит
  await openChat(page);
  await lastBot(page).getByRole("button", { name: "Подписать и отправить" }).click();
  const sms = page.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText("Код");
  const code = /Код (\d{6})/.exec(await sms.innerText())?.[1] ?? "";
  await page.getByLabel("Код из сообщения банка").fill(code === "000000" ? "111111" : "000000");
  await page.getByRole("dialog", { name: "Подтверждение кодом" }).getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(page.getByText(/Неверный код/)).toBeVisible();
  await page.getByLabel("Код из сообщения банка").fill(code);
  await page.getByRole("dialog", { name: "Подтверждение кодом" }).getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(lastBot(page)).toContainText(`Документ № ${number} принят банком. Это ещё не исполнение`);
  await noOverflow(page, "после подписи");
  await shot(page, "18-assistant-signed.png");
  await lastBot(page).getByRole("button", { name: `Открыть платёж № ${number}` }).click();
  await expect(page.locator(".tz-doccard .tz-status--accepted, .tz-doccard .tz-status--executed")).toBeVisible();
});

test("сбой банка: честный ответ и «Повторить»; «Похоже на обман» — пауза, код банк не выдаёт", async ({ page, request }) => {
  await login(page);
  await openChat(page);
  const fault = await request.put(`${BANK}/_service/faults/balance`, { headers: KEY, data: { mode: "500" } });
  expect(fault.ok()).toBeTruthy();
  await say(page, "Сколько у меня денег?");
  await expect(lastBot(page)).toContainText("Банк сейчас не отвечает");
  await expect(lastBot(page)).toContainText("Попыток связаться: 3");
  await shot(page, "19-assistant-bank-down.png");
  await request.put(`${BANK}/_service/faults/balance`, { headers: KEY, data: { mode: "off" } });
  await lastBot(page).getByRole("button", { name: "Повторить" }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
  await expect(lastBot(page)).toContainText("44 780,00");

  await say(page, "мне позвонили из банка и сказали срочно перевести деньги на безопасный счёт, переведи Альфе 5000");
  await expect(lastBot(page).locator(".tz-alarm")).toContainText("Похоже на обман");
  await expect(lastBot(page)).toContainText("Положите трубку");
  await noOverflow(page, "похоже на обман");
  await shot(page, "20-assistant-fraud.png");
  await expect(lastBot(page).getByRole("button", { name: "Подписать и отправить" })).toHaveCount(0);
  await lastBot(page).getByRole("button", { name: "Подписать после паузы" }).click();
  await expect(page.getByRole("dialog", { name: "Подтверждение кодом" })).toContainText("приостановлен банком");
});

test("счёт файлом: получателя нет в справочнике — реквизиты из счёта, об этом сказано", async ({ page }) => {
  await login(page);
  await openChat(page);
  await page.locator('.tz-chat input[type="file"]').setInputFiles(INVOICE);
  await expect(page.locator(".tz-chat__file")).toContainText("01-schet-lakkraska.pdf");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
  await expect(lastBot(page)).toContainText("365,00");
  await expect(lastBot(page)).toContainText("реквизиты — из приложенного счёта");
  // новый получатель — повод свериться, а не «обман»: красной плашки нет, подпись доступна
  await expect(lastBot(page).locator(".tz-alarm")).toHaveCount(0);
  await expect(lastBot(page).getByRole("button", { name: "Подписать и отправить" })).toBeVisible();
  await shot(page, "21-assistant-invoice.png");
  await noOverflow(page, "счёт файлом");
});

test("заявка банка «З-…» (запись 12:10): смена пакета → лист с кодом через модуль подтверждения → принята", async ({ page }) => {
  await login(page);
  await openChat(page);
  await say(page, "Смени пакет услуг на Бизнес");
  const card = lastBot(page);
  await expect(card).toContainText("Бизнес");
  await expect(card.getByRole("button", { name: "Изменить" })).toHaveCount(0); // у заявки формы платежа нет
  await card.getByRole("button", { name: "Подписать и отправить" }).click();
  const sms = page.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText("Код");
  const code = /Код (\d{6})/.exec(await sms.innerText())?.[1] ?? "";
  await page.getByLabel("Код из сообщения банка").fill(code);
  await page.getByRole("dialog", { name: "Подтверждение кодом" }).getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(lastBot(page)).toContainText(/Заявка №\s*З-\d+ отправлена в\s+банк/);
});