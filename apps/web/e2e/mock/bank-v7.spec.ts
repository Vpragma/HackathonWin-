import { expect, test, type Locator, type Page } from "@playwright/test";

// Экраны банка вида v7 «Лист». Здесь — ошибки, найденные обходом первых сборок 01.12.2026: на каждую осталась проверка.

async function go(page: Page, to: string): Promise<void> {
  // переход внутри приложения: данные заглушки живут в памяти страницы, перезагрузка их сбросит
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(600);
}

async function enter(page: Page, baseURL: string | undefined, bank: "a" | "b" = "a"): Promise<void> {
  await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
  if (bank === "b") await page.addInitScript(() => sessionStorage.setItem("hw.bank.v1", "b"));
  await page.goto(`${baseURL}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
  await page.waitForURL(/\/$/);
}

const box = async (x: Locator) => (await x.first().boundingBox())!;

test("аналитика: шапка листа во всю ширину, кольцо, месяцы и статьи не ложатся друг на друга", async ({ page, baseURL }, info) => {
  const mobile = info.project.name.includes("mobile");
  await enter(page, baseURL);
  await go(page, "/analytics");
  await page.locator(".duo6 .bars__row").first().waitFor();
  await page.locator(".duo6 .columns__label").first().waitFor();
  const sheet = await box(page.locator(".duo6"));
  const head = await box(page.locator(".duo6 > .p7-head"));
  expect(Math.abs(head.width - sheet.width), "шапка во всю ширину").toBeLessThanOrEqual(1);
  const ring = await box(page.locator(".duo6 .ring-tile"));
  const months = await box(page.locator(".duo6 > .panel"));
  const list = await box(page.locator(".duo6__list"));
  const order = mobile ? [head, ring, list, months] : [head, ring, months, list];
  for (let i = 1; i < order.length; i++) expect(order[i].y, `часть ${i} ниже прошлой`).toBeGreaterThanOrEqual(order[i - 1].y + order[i - 1].height - 1);
  const svg = await box(page.locator(".duo6 .donut__svg"));
  expect(svg.y + svg.height, "кольцо внутри своей части").toBeLessThanOrEqual(ring.y + ring.height + 1);
  const toggle = await box(page.locator(".duo6__list .panel__head > .segmented"));
  expect(toggle.y, "переключатель — в строке статей").toBeGreaterThanOrEqual(list.y);
  expect(toggle.x + toggle.width).toBeLessThanOrEqual(sheet.x + sheet.width);
  // столбцы месяцев — во всю ширину листа: подписи не мельчают
  const chart = await box(page.locator(".duo6 .columns__svg"));
  expect(chart.width).toBeGreaterThanOrEqual(sheet.width - 64);
});

test("операции: обороты одного кегля; на телефоне направление выбирают графы, второго ряда отбора нет", async ({ page, baseURL }, info) => {
  await enter(page, baseURL);
  await go(page, "/statement");
  await page.locator(".flow__amount").first().waitFor();
  const sizes = await page.locator(".flow__amount").evaluateAll((els) => els.map((el) => getComputedStyle(el).fontSize));
  expect(new Set(sizes).size).toBe(1);
  // сумма целиком в своей графе
  const out = await page.locator(".flow").evaluateAll((cells) => cells.filter((c) => c.querySelector(".flow__amount")!.getBoundingClientRect().right > c.getBoundingClientRect().right + 0.5).length);
  expect(out).toBe(0);
  const filter = page.locator(".statement .filterbar > .segmented");
  if (!info.project.name.includes("mobile")) await expect(filter).toBeVisible();
  else {
    await expect(filter).toBeHidden();
    await page.locator(".flow").filter({ hasText: "Поступило" }).click();
    await expect(page.locator(".flow").filter({ hasText: "Поступило" })).toHaveAttribute("aria-pressed", "true");
  }
});

test("«Брама», отчёты: имя статьи слева, доля и сумма справа, листы одной ширины", async ({ page, baseURL }, info) => {
  await enter(page, baseURL, "b");
  await go(page, "/analytics");
  await page.locator(".bb-bars > li").first().waitFor();
  const bad = await page.locator(".bb-bars").evaluateAll((lists) =>
    lists.flatMap((list) => {
      const block = list.getBoundingClientRect();
      return Array.from(list.children).flatMap((li) => {
        const name = li.querySelector(".bb-bars__name")!;
        const range = document.createRange();
        range.selectNodeContents(name);
        const words = range.getBoundingClientRect();
        const next = (li.querySelector(".bb-bars__share") ?? li.querySelector(".bb-bars__sum"))!.getBoundingClientRect();
        const sum = li.querySelector(".bb-bars__sum")!.getBoundingClientRect();
        const text = name.textContent;
        return [words.left > block.left + 2 && `«${text}» не у левого края`, words.right > next.left && `«${text}» заходит на число`, sum.right < block.right - 2 && `сумма «${text}» не у правого края`].filter(Boolean);
      });
    }),
  );
  expect(bad).toEqual([]);
  if (info.project.name.includes("mobile")) {
    const widths = await page.locator(".bb .bb-block").evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().width)));
    expect(new Set(widths).size, widths.join(", ")).toBe(1);
  }
});

test("обзор: срок — на первом экране, на компьютере есть и «Ближайшие платежи»", async ({ page, baseURL }, info) => {
  const mobile = info.project.name.includes("mobile");
  await enter(page, baseURL);
  await go(page, "/bank");
  const due = await box(page.locator(".b7-due"));
  const field = await box(page.locator(".askbar"));
  expect(due.y + due.height, "срок целиком над полем").toBeLessThanOrEqual(field.y);
  if (!mobile) await expect(page.getByRole("region", { name: "Ближайшие платежи" })).toBeVisible();
});

test("«Брама», счёт: «Заплатить» — одной кнопкой внизу карточки, во всю ширину без полей", async ({ page, baseURL }) => {
  await enter(page, baseURL, "b");
  await go(page, "/bank");
  const sheet = await box(page.locator(".bb-account"));
  const pay = await box(page.locator(".bb-account").getByRole("button", { name: "Заплатить" }));
  expect(sheet.width - pay.width).toBeLessThanOrEqual(80);
  expect(pay.height).toBeGreaterThanOrEqual(48);
  expect(sheet.y + sheet.height - pay.y - pay.height).toBeLessThanOrEqual(40);
});

test("окно Telegram 390×664 и телефон 360×740: на «Обзоре» «Заплатить» — над полем помощника", async ({ page, baseURL }, info) => {
  test.skip(!info.project.name.includes("mobile"), "только телефон");
  await enter(page, baseURL);
  for (const [width, height] of [[390, 664], [360, 740]] as const) {
    await page.setViewportSize({ width, height });
    await go(page, "/documents");
    await go(page, "/bank");
    const pay = await box(page.locator(".b7-account").getByRole("button", { name: "Заплатить" }));
    const field = await box(page.locator(".askbar"));
    expect(pay.y + pay.height, `${width}×${height}`).toBeLessThanOrEqual(field.y + 1);
  }
});

// ---------- вторая слепая проверка (work/design-v7/verdict-2.md): пункты 7, 10 и 12 ----------

async function say(page: Page, text: string): Promise<void> {
  const before = await page.locator("article.turn").count();
  await page.getByLabel("Сообщение помощнику").last().fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
  await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 20_000 });
}

test("обзор: суммы срока и бумаг — на одной вертикали, закладка у каждой ждущей, у «На паузе» — знак", async ({ page, baseURL }) => {
  await enter(page, baseURL);
  await say(page, "Заплати Ковалёву 800 за аренду");
  await say(page, "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await go(page, "/bank");
  await page.locator(".tile--awaiting .row__sum").first().waitFor();
  const rights = await page.locator(".b7-due .p7-row__a, .tile--awaiting .row__sum").evaluateAll((els) => els.map((el) => el.getBoundingClientRect().right));
  expect(rights.length).toBeGreaterThanOrEqual(3);
  expect(Math.max(...rights) - Math.min(...rights), rights.join(", ")).toBeLessThanOrEqual(1);
  const ready = Number(await page.locator(".tile--awaiting .count-badge").textContent());
  await expect(page.locator(".tile--awaiting .p7-flag")).toHaveCount(ready);
  // закладка числа не касается
  const over = await page.locator(".tile--awaiting .row:has(> .p7-flag)").evaluateAll((rows) => rows.filter((r) => r.querySelector(".p7-flag")!.checkVisibility() && r.querySelector(".p7-flag")!.getBoundingClientRect().left < r.querySelector(".row__sum")!.getBoundingClientRect().right).length);
  expect(over).toBe(0);
  const sign = await page.locator(".tile--awaiting .rows__sub").evaluate((el) => {
    const st = getComputedStyle(el, "::before");
    return { w: parseFloat(st.width), color: st.backgroundColor };
  });
  expect(sign.w).toBeGreaterThanOrEqual(16);
  expect(sign.color).not.toBe("rgba(0, 0, 0, 0)");
  await expect(page.locator(".tile--awaiting").getByRole("link", { name: "Открыть и подписать" })).toBeVisible();
});

test("обзор: на картине — месяцы, шкала не меньше чем двумя числами, приход — с днём и именем", async ({ page, baseURL }) => {
  await enter(page, baseURL);
  await go(page, "/bank");
  const picture = page.locator(".b7-account .m7");
  await expect(picture.locator(".m7__axis")).toContainText("октябрь");
  await expect(picture.locator(".m7__axis")).toContainText("ноябрь");
  expect(await picture.locator(".m7__grade").count()).toBeGreaterThanOrEqual(2);
  await expect(picture.locator(".m7__who").first()).toHaveText(/^\d{2}\.11 \S/); // слова рядом — про ноябрь
  const field = await box(picture.locator(".m7__field"));
  for (const part of await picture.locator(".m7__grade, .m7__mark").all()) {
    const r = await box(part);
    expect(r.x).toBeGreaterThanOrEqual(field.x);
    expect(r.x + r.width).toBeLessThanOrEqual(field.x + field.width + 0.5);
    expect(r.y).toBeGreaterThanOrEqual(field.y - 2);
  }
  // слова оси не налезают друг на друга
  const spans = await picture.locator(".m7__axis > span").evaluateAll((els) => els.filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect()).map((r) => [r.left, r.right]).sort((a, b) => a[0] - b[0]));
  for (let i = 1; i < spans.length; i++) expect(spans[i][0]).toBeGreaterThanOrEqual(spans[i - 1][1] - 0.5);
});

test("вид v8: знака банка волнами в шапке карточки нет — заголовок читается целиком", async ({ page, baseURL }) => {
  await enter(page, baseURL);
  for (const route of ["/bank", "/statement", "/analytics"]) {
    await go(page, route);
    const head = page.locator(".app4__scroll .p7-head").first();
    await head.waitFor();
    const cut = await head.evaluate((el) => {
      const title = el.querySelector(".p7-head__title")!;
      const net = el.querySelector(".p7-net");
      return { net: net ? net.checkVisibility() : false, over: title.scrollWidth - title.clientWidth };
    });
    expect(cut.net, route).toBe(false);
    expect(cut.over, route).toBeLessThanOrEqual(0);
  }
});

test("обзор на телефоне: разделы банка — строкой под листом счёта, срок под ними, всё над полем", async ({ page, baseURL }, info) => {
  test.skip(!info.project.name.includes("mobile"), "только телефон");
  await enter(page, baseURL);
  await go(page, "/bank");
  const sheet = await box(page.locator(".b7-account"));
  const row = await box(page.locator(".bank4__sections"));
  const due = await box(page.locator(".b7-due"));
  const field = await box(page.locator(".askbar"));
  expect(row.y).toBeGreaterThanOrEqual(sheet.y + sheet.height - 1);
  expect(due.y).toBeGreaterThanOrEqual(row.y + row.height - 8);
  expect(due.y + due.height).toBeLessThanOrEqual(field.y);
  for (const name of ["Платежи и документы", "Операции", "Аналитика", "Продукты"]) {
    const link = await box(page.locator(".bank4__sections").getByRole("link", { name }));
    expect(link.height, name).toBeGreaterThanOrEqual(43.5);
    expect(link.x + link.width, name).toBeLessThanOrEqual(390);
  }
});
