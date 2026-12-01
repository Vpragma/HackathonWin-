import { expect, test, type Page } from "@playwright/test";
import { lowContrast } from "../lib/legible";

// Вид один — «Ночь», светлая и тёмная (запись человека 30.11.2026, 14:55, пункт 3): палитр, вариантов раскладки и
// примерки шрифтов нет ни в меню, ни в адресе, ни в памяти браузера.

const OLD = ["veza.palette", "veza.accent", "veza.home", "veza.variant", "veza.font"];

/** Всё, что отличало бы один вид от другого: токены, шрифт, фон, кнопка и метки на корне документа. */
async function look(page: Page) {
  await page.getByRole("button", { name: "Войти как демо-ИП" }).waitFor();
  return page.evaluate(() => {
    const root = getComputedStyle(document.documentElement);
    const tokens = ["--color-bg", "--color-surface", "--color-text", "--color-brand", "--color-accent", "--color-field", "--font-sans", "--radius-lg", "--text-md"];
    const button = getComputedStyle(document.querySelector(".button--primary")!);
    return {
      tokens: tokens.map((t) => `${t}: ${root.getPropertyValue(t).trim()}`),
      page: root.backgroundColor,
      button: [button.backgroundColor, button.color, button.fontFamily, button.borderRadius],
      marks: document.documentElement.getAttributeNames().filter((n) => !["lang", "data-theme", "data-face", "data-bank"].includes(n)),
      // банк — не «вид»: метку ставит вход в банк; адрес и память браузера её не меняют (сравнивается вместе со всем)
      bank: document.documentElement.dataset.bank,
      theme: document.documentElement.dataset.theme,
    };
  });
}

test("старые параметры адреса и сохранённый выбор вида ничего не меняют", async ({ page, baseURL }, info) => {
  const theme = info.project.name.endsWith("light") ? "light" : "dark";
  await page.goto(`${baseURL}/login?theme=${theme}`);
  const clean = await look(page);
  expect(clean.marks).toEqual([]);
  expect(clean.bank, "без выбора банка — первый").toBe("a");

  for (const query of ["palette=b", "palette=vishnya", "variant=b", "font=rubik", "home=b", "accent=amber", "look=b"]) {
    await page.goto(`${baseURL}/login?theme=${theme}&${query}`);
    expect(await look(page), query).toEqual(clean);
  }

  await page.evaluate((keys) => {
    for (const key of keys) for (const value of ["b"]) {
      window.localStorage.setItem(key, value);
      window.sessionStorage.setItem(key, value);
    }
  }, OLD);
  await page.goto(`${baseURL}/login?theme=${theme}`);
  expect(await look(page), "сохранённый выбор").toEqual(clean);
  // и сам выбор стёрт, а не ждёт своего часа
  expect(await page.evaluate((keys) => keys.filter((k) => window.localStorage.getItem(k) ?? window.sessionStorage.getItem(k)), OLD)).toEqual([]);
});

test("сохранённое название прошлого вида вместо темы — тёмная «Ночь»", async ({ page, baseURL }) => {
  for (const old of ["b", "c", "vishnya", "ultramarin", "pushcha", "chernila", "marshrut"]) {
    await page.goto(`${baseURL}/login`);
    await page.evaluate((v) => window.localStorage.setItem("veza.theme", v), old);
    await page.goto(`${baseURL}/login?theme=${old}`);
    await expect(page.locator("html"), old).toHaveAttribute("data-theme", "dark");
  }
});

test("в меню профиля — только светлая и тёмная, выбора палитр нет", async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.getByRole("button", { name: "Меню профиля" }).click();
  const menu = page.getByRole("menu");
  await expect(menu.locator(".theme-toggle__item")).toHaveCount(2);
  await expect(menu).not.toContainText(/палитр|Ультрамарин|Пуща|Вишня|оттенок/i);
  await menu.getByRole("button", { name: "Светлая" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await menu.getByRole("button", { name: "Тёмная" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

// ---------- 12.15: один край, меню на месте, поле помощника и три вида кнопок на каждом экране ----------

const ROUTES = ["/", "/bank", "/documents", "/statement", "/analytics", "/products", "/products?tab=credit", "/capabilities", "/sign"];

async function go(page: Page, to: string) {
  // переход внутри приложения: данные заглушки живут в памяти страницы, перезагрузка их сбросит
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(500);
}

const login = async (page: Page, baseURL: string | undefined) => {
  await page.goto(`${baseURL}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
};

/** Края того, что человек видит: лист (на столе их стопка — берём верхний) и поле помощника: под листом или на полях справа. */
const edges = (page: Page) =>
  page.evaluate(() => {
    const seen = (sel: string) => Array.from(document.querySelectorAll<HTMLElement>(sel)).filter((el) => el.checkVisibility() && el.getBoundingClientRect().width > 0);
    const sheets = seen(".app4__scroll :is(.p7, .p7-scope)").filter((el) => !el.parentElement?.closest(".p7, .p7-scope")).map((el) => el.getBoundingClientRect());
    const column = sheets.length ? { left: Math.min(...sheets.map((r) => r.left)), right: sheets.reduce((a, b) => (b.left < a.left - 1 || (Math.abs(b.left - a.left) <= 1 && b.width > a.width) ? b : a)).right } : null;
    const field = seen(".composer__box").at(-1)?.getBoundingClientRect();
    return {
      column: column ? [Math.round(column.left), Math.round(column.right)] : null,
      field: field ? [Math.round(field.left), Math.round(field.right), Math.round(field.bottom)] : null,
      menu: seen(".side__link").map((el) => Math.round(el.getBoundingClientRect().top)),
      vw: window.innerWidth,
      vh: window.innerHeight,
    };
  });

test("один левый и правый край у всех экранов, поле помощника — на каждом, меню стоит на месте", async ({ page, baseURL }, info) => {
  test.setTimeout(120_000);
  await login(page, baseURL);
  const mobile = info.project.name.includes("mobile");
  let first: Awaited<ReturnType<typeof edges>> | null = null;
  const bad: string[] = [];
  const check = async (name: string) => {
    const e = await edges(page);
    first ??= e;
    if (!e.column) bad.push(`${name}: колонки не видно`);
    if (!e.field) bad.push(`${name}: нет поля «Напишите, что нужно»`);
    if (e.column && first.column && e.column.some((x, i) => Math.abs(x - first!.column![i]) > 1)) bad.push(`${name}: колонка ${e.column} вместо ${first.column}`);
    if (mobile && e.field && e.column && (Math.abs(e.field[0] - e.column[0]) > 1 || Math.abs(e.field[1] - e.column[1]) > 1)) bad.push(`${name}: поле ${e.field.slice(0, 2)} не по листу ${e.column}`);
    // на компьютере поле — на полях справа: на каждом экране на одном месте и листа не касается
    if (!mobile && e.field && first.field && e.field.some((x, i) => Math.abs(x - first!.field![i]) > 1)) bad.push(`${name}: поле ${e.field} вместо ${first.field}`);
    if (!mobile && e.field && e.column && e.field[0] < e.column[1]) bad.push(`${name}: поле ${e.field.slice(0, 2)} заходит на лист ${e.column}`);
    if (e.field && e.field[2] > e.vh) bad.push(`${name}: поле ниже окна`);
    if (JSON.stringify(e.menu) !== JSON.stringify(first.menu)) bad.push(`${name}: меню ${e.menu} вместо ${first.menu}`);
  };
  for (const route of ROUTES) {
    await go(page, route);
    await check(route);
  }
  // разговор с карточкой подписи: та же колонка, «Ждут подписи» меню не двигает
  await go(page, "/");
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").first().waitFor();
  await page.waitForTimeout(600);
  await check("разговор");
  if (!mobile) expect(first!.menu.length).toBe(6); // пять разделов и «Ждут подписи»
  expect(bad, bad.join("\n")).toEqual([]);
});

test("кнопки трёх видов: залитая, тональная, текстом — одной высоты и скругления; рамки нет у главной, у второстепенной — не толще волоса", async ({ page, baseURL }) => {
  test.setTimeout(120_000);
  await login(page, baseURL);
  const bad = new Set<string>();
  const collect = async (where: string) => {
    const found = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>(".app4 .button"))
        .filter((el) => el.checkVisibility())
        .map((el) => {
          const st = getComputedStyle(el);
          const kind = ["button--primary", "button--sign", "button--secondary", "button--text", "button--quiet"].find((k) => el.classList.contains(k));
          const sheet = el.closest(".p7, .p7-scope")?.getBoundingClientRect();
          const box = el.getBoundingClientRect();
          // полоса листа: от края до края, углов у неё нет — их даёт лист
          const strip = Boolean(sheet && Math.abs(box.left - sheet.left) <= 1 && Math.abs(box.right - sheet.right) <= 1);
          return { text: (el.textContent ?? "").trim().slice(0, 30), kind, radius: st.borderTopLeftRadius, strip, border: st.borderTopWidth, height: Math.round(box.height) };
        }),
    );
    for (const b of found) {
      if (!b.kind) bad.add(`${where}: «${b.text}» — не одного из трёх видов`);
      // вид v8: скругление одно на все кнопки — 14
      if (b.radius !== "14px" && !(b.strip && b.radius === "0px")) bad.add(`${where}: «${b.text}» — скругление ${b.radius}`);
      // слепая проверка «Листа», п. 11: тихие действия должны выглядеть кнопками — рамка ровно 1 px; у главной рамки нет
      const quiet = b.kind !== "button--primary" && b.kind !== "button--sign";
      if (b.border !== "0px" && !(quiet && b.border === "1px")) bad.add(`${where}: «${b.text}» — рамка ${b.border}`);
      if (b.height < 32) bad.add(`${where}: «${b.text}» — высота ${b.height}`);
    }
  };
  for (const route of ROUTES) {
    await go(page, route);
    await collect(route);
  }
  await go(page, "/");
  for (const text of ["Заплати Ковалёву 800 за аренду", "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт"]) {
    await page.getByLabel("Сообщение помощнику").fill(text);
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await page.waitForTimeout(1800);
    await collect(text);
  }
  expect([...bad], [...bad].join("\n")).toEqual([]);
});

test("лицо помощника: адрес показывает, меню выбирает и запоминает; знак, имя и слова меняются вместе", async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/login?face=1`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  await expect(page.locator("html")).toHaveAttribute("data-face", "1");
  const name = page.locator(".assistant-name__text, .mtop__name").filter({ visible: true }).first();
  await expect(name).toHaveText("Скарбник");
  // знак нарисован маской: берём то, что на экране, а не переменную, из которой она сделана
  const mark = () => page.locator(".p7-pen").filter({ visible: true }).first().evaluate((el) => getComputedStyle(el).maskImage);
  const key = await mark();
  expect(key).toContain("mark-skarbnik");
  // адрес выбора не запоминает
  expect(await page.evaluate(() => window.localStorage.getItem("veza.face"))).toBeNull();

  await page.getByRole("button", { name: "Меню профиля" }).click();
  const faces = page.getByRole("group", { name: "Лицо помощника" });
  await expect(faces.getByRole("button")).toHaveCount(3);
  await faces.getByRole("button", { name: "Лад" }).click();
  await expect(name).toHaveText("Лад");
  expect(await mark()).not.toBe(key);
  expect(await page.evaluate(() => window.localStorage.getItem("veza.face"))).toBe("3");

  // выбранное лицо встречает и при следующем входе
  await page.goto(`${baseURL}/login`);
  await expect(page.locator("html")).toHaveAttribute("data-face", "3");
});

test("слова человека — строкой без заливки и пузыря, по левому краю слов Писаря и целиком в столбце", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Скажи, пожалуйста, сколько у меня сейчас денег на расчётном счёте и что из этого можно потратить до конца недели?");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator("article.turn[data-phase='done']").first().waitFor();
  await page.waitForTimeout(400);
  const seen = await page.locator("article.turn").last().evaluate((turn) => {
    const text = turn.querySelector<HTMLElement>(".turn__text")!;
    const range = document.createRange();
    range.selectNodeContents(text);
    const rects = Array.from(range.getClientRects()).filter((r) => r.width > 0);
    const st = getComputedStyle(text);
    const who = turn.querySelector<HTMLElement>(".turn__who")!.getBoundingClientRect();
    return {
      fill: st.backgroundColor,
      image: st.backgroundImage,
      border: st.borderTopWidth,
      left: Math.round(Math.min(...rects.map((r) => r.left))),
      right: Math.round(Math.max(...rects.map((r) => r.right))),
      who: [Math.round(who.left), Math.round(who.right)],
    };
  });
  expect([seen.fill, seen.image, seen.border], JSON.stringify(seen)).toEqual(["rgba(0, 0, 0, 0)", "none", "0px"]);
  expect(Math.abs(seen.left - seen.who[0]), JSON.stringify(seen)).toBeLessThanOrEqual(8);
  expect(seen.right, JSON.stringify(seen)).toBeLessThanOrEqual(seen.who[1] + 1);
});

test("«Недавние»: прошлый разговор — в колонке слева, нажатие возвращает его реплики", async ({ page, baseURL }, info) => {
  test.skip(info.project.name.includes("mobile"), "колонка слева — на компьютере");
  await login(page, baseURL);
  const past = page.getByRole("region", { name: "Недавние" });
  await expect(past).toHaveCount(0);
  await page.getByLabel("Сообщение помощнику").fill("Сколько у меня денег?");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator("article.turn[data-phase='done']").first().waitFor();
  await page.getByRole("button", { name: "Новый разговор" }).click();
  await expect(page.locator("article.turn")).toHaveCount(0);
  await past.getByRole("button", { name: "Сколько у меня денег?" }).click();
  await expect(page.locator("article.turn .turn__text")).toHaveText(["Сколько у меня денег?"]);
});

test("крупные суммы набраны одинаково: у числа листа копейки вдвое мельче рублей и код валюты одного кегля, у числа ответа код вдвое мельче", async ({ page, baseURL }) => {
  test.setTimeout(90_000);
  await login(page, baseURL);
  const bad = new Set<string>();
  let seen = 0;
  const collect = async (where: string) => {
    const found = await page.evaluate(() => {
      const out: { text: string; big: boolean; ratio: number; sheet?: boolean; cur?: number }[] = [];
      // главное число листа: рубли группами, копейки и код валюты — своими частями
      for (const n of document.querySelectorAll<HTMLElement>(".app4 .p7-amount__n")) {
        if (!n.checkVisibility()) continue;
        const px = (sel: string) => parseFloat(getComputedStyle(n.querySelector(sel) ?? n).fontSize);
        out.push({ text: (n.textContent ?? "").trim(), big: true, sheet: true, ratio: px(".p7-amount__k") / px(".p7-amount__g"), cur: n.querySelector(".p7-amount__c") ? px(".p7-amount__c") : undefined });
      }
      const walker = document.createTreeWalker(document.querySelector(".app4")!, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const el = n.parentElement;
        const text = (n.textContent ?? "").trim();
        if (!el || !/^[\d\s\u00a0]+,\d{2}/.test(text) || !el.checkVisibility()) continue;
        const size = parseFloat(getComputedStyle(el).fontSize);
        if (size < 28) continue;
        const box = el.closest(".big-money");
        const cur = box?.querySelector(".big-money__cur");
        out.push({ text, big: Boolean(box), ratio: cur ? parseFloat(getComputedStyle(cur).fontSize) / size : 0 });
      }
      return out;
    });
    for (const m of found) {
      seen += 1;
      if (!m.big) bad.add(`${where}: «${m.text}» набрана по-своему`);
      else if (Math.abs(m.ratio - 0.5) > 0.02) bad.add(`${where}: у «${m.text}» ${m.sheet ? "копейки" : "код валюты"} ${m.ratio}`);
      if (m.sheet && m.cur !== undefined && (m.cur < 13 || m.cur > 24)) bad.add(`${where}: у «${m.text}» код валюты ${m.cur}px`);
    }
  };
  for (const route of ROUTES) {
    await go(page, route);
    await collect(route);
  }
  await go(page, "/");
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").first().waitFor();
  await page.waitForTimeout(500);
  await collect("карточка подписи");
  expect([...bad], [...bad].join("\n")).toEqual([]);
  expect(seen).toBeGreaterThanOrEqual(4);
});

/** Нижний край того, что должно быть видно, — не ниже поля разговора. */
async function aboveField(page: Page, selector: string) {
  return page.evaluate((sel) => {
    const all = Array.from(document.querySelectorAll<HTMLElement>(sel)).filter((el) => el.checkVisibility());
    const last = all[all.length - 1];
    const field = document.querySelector<HTMLElement>(".assistant__composer");
    const edge = field?.checkVisibility() ? field.getBoundingClientRect().top : window.innerHeight; // поля нет (шаг с кодом на телефоне) — низ окна
    return last ? Math.round(edge - last.getBoundingClientRect().bottom) : null;
  }, selector);
}

test("окно «телефон» — там, где ждут кода: на других экранах его нет, меню открывается поверх, шаг с кодом виден целиком", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").last().getByRole("button", { name: "Подписать платёж" }).click();
  const phone = page.getByRole("complementary", { name: "Телефон, демо" });
  await expect(phone).toBeVisible();
  // курсор уже в поле кода: печатать можно сразу
  await expect(page.getByLabel("Код из SMS")).toBeFocused();
  await page.waitForTimeout(400);
  expect(await aboveField(page, ".code-entry")).toBeGreaterThanOrEqual(0);
  expect(await lowContrast(page)).toEqual([]);
  // ни одно из действий шага не красное: «Назад к платежу» ничего не отменяет
  const colors = await page.locator(".code-entry .button--text").evaluateAll((els) => els.map((el) => getComputedStyle(el).color));
  expect(new Set(colors).size).toBe(1);

  await page.getByRole("button", { name: "Меню профиля" }).filter({ visible: true }).first().click();
  const onTop = await page.locator(".client-menu__panel").evaluate((panel) => {
    const r = panel.getBoundingClientRect();
    return [0.1, 0.5, 0.9].every((k) => panel.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height * k)));
  });
  expect(onTop).toBe(true);
  await page.keyboard.press("Escape");

  for (const route of ["/bank", "/documents", "/analytics"]) {
    await go(page, route);
    await expect(phone, route).toBeHidden();
  }
  // вернулись к карточке: кода никто не ждёт — окна нет; нажали «Подписать» снова — код ждут, и окно снова на экране
  await go(page, "/");
  const again = page.locator(".sign-card").last().getByRole("button", { name: "Подписать платёж" });
  await expect(again).toBeVisible();
  await expect(phone).toBeHidden();
  await again.click();
  await expect(phone).toBeVisible();
});

test("вопрос антимошенника виден целиком: все ответы — над полем разговора", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.getByRole("button", { name: "Всё равно продолжить" }).click();
  await page.waitForTimeout(400);
  expect(await aboveField(page, ".fraud-stop__question")).toBeGreaterThanOrEqual(0);
  const out = await page.locator(".fraud-stop").last().evaluate((card) => {
    const box = card.getBoundingClientRect();
    return Array.from(card.querySelectorAll(".button")).filter((b) => b.getBoundingClientRect().right > box.right || b.getBoundingClientRect().left < box.left).map((b) => b.textContent);
  });
  expect(out).toEqual([]);
});

test("«Ждут подписи» — одна строка в колонке на любом экране; число равно числу строк под заголовком", async ({ page, baseURL }, info) => {
  const mobile = info.project.name.includes("mobile");
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".fraud-stop").first().waitFor();
  if (!mobile) {
    const places = new Set<string>();
    for (const route of ROUTES) {
      await go(page, route);
      const link = page.locator(".side__sign");
      await expect(link, route).toBeVisible();
      await expect(link.locator(".side__count"), route).toHaveText("1");
      // под шапкой и над профилем, а не в самом низу колонки; на меню разделов не ложится (вид v7: бумаги — выше разделов)
      const [head, nav, foot, box] = await Promise.all([
        page.locator(".side__new").evaluate((el) => el.getBoundingClientRect().bottom),
        page.locator(".side__nav").evaluate((el) => ({ top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom })),
        page.locator(".side__foot").evaluate((el) => el.getBoundingClientRect().top),
        page.locator(".side__group[data-papers]").evaluate((el) => ({ top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom })),
      ]);
      expect(box.top, route).toBeGreaterThanOrEqual(head - 1);
      expect(box.bottom, route).toBeLessThanOrEqual(foot + 1);
      expect(box.bottom <= nav.top + 1 || box.top >= nav.bottom - 1, `${route}: бумаги и меню`).toBe(true);
      places.add(JSON.stringify(await link.evaluate((el) => [Math.round(el.getBoundingClientRect().left), Math.round(el.getBoundingClientRect().top)])));
    }
    expect([...places]).toHaveLength(1);
  }
  // «Обзор»: документ на паузе — под своим заголовком и в число ждущих не входит
  await go(page, "/bank");
  const tile = page.locator(".tile--awaiting");
  await expect(tile.locator(".count-badge")).toHaveText("1");
  await expect(tile.locator(".rows__sub")).toHaveText("На паузе");
});

test("голос помощника — на каждом экране банка: одна строка и действие; на телефоне перо на экране одно", async ({ page, baseURL }, info) => {
  const mobile = info.project.name.includes("mobile");
  await login(page, baseURL);
  for (const route of ["/bank", "/documents", "/statement", "/analytics", "/products"]) {
    await go(page, route);
    await expect(page.locator(".says").first(), route).toBeVisible();
    if (mobile) expect(await page.locator(".assistant-mark, .p7-pen").filter({ visible: true }).count(), `${route}: перо`).toBe(1);
  }
  // на главной помощник говорит то, что заметил по датам
  await go(page, "/");
  await expect(page.locator(".p7-hello .p7-voice")).toContainText(/ФСЗН|подписи|подпись/);
  if (mobile) expect(await page.locator(".assistant-mark, .p7-pen").filter({ visible: true }).count(), "главная: перо").toBe(1);
});

test("знаки — одним языком: объёмных картинок на плитках, карточках и списках нет, край знака — по краю подписи", async ({ page, baseURL }) => {
  await login(page, baseURL);
  for (const route of ["/", "/documents", "/products", "/products?tab=accounts", "/bank"]) {
    await go(page, route);
    const art = await page.locator(".app4__main .art").filter({ visible: true }).count();
    const empty = await page.locator(".app4__main .empty-note .art").filter({ visible: true }).count();
    expect(art - empty, route).toBe(0);
  }
  await go(page, "/documents");
  // знак, если он есть, стоит по краю подписи; у бланков вида v7 знака нет — подписи отступают от края бланка одинаково
  const left = await page.locator(".quick6__tile").evaluateAll((tiles) =>
    tiles.map((tile) => {
      const label = tile.querySelector(".quick6__label")!.getBoundingClientRect().left;
      const duo = tile.querySelector<HTMLElement>(".duo");
      return { mark: duo?.checkVisibility() ? Math.abs(duo.getBoundingClientRect().left - label) : 0, label: Math.round(label - tile.getBoundingClientRect().left) };
    }),
  );
  expect(left.filter((x) => x.mark > 2)).toEqual([]);
  expect(new Set(left.map((x) => x.label)).size).toBe(1);
});

test("карточка обмана на телефоне — указание, звонок в банк, «Отменить платёж», остановленный лист и «Почему так?» целиком на первом экране, опасное действие — текстом", async ({ page, baseURL }, info) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".fraud-stop").first().waitFor();
  await page.waitForTimeout(500);
  await expect(page.getByRole("button", { name: "Всё равно продолжить" })).toHaveClass(/button--text/);
  await expect(page.locator("button.proc").last()).toHaveText(/Остановил/);
  if (!info.project.name.includes("mobile")) return;
  // вид v7: «стоп» — плакат. Слова человека, «Почему так?», всё, что делать, и остановленный документ — до поля; признаки — следом
  for (const part of [".fraud-stop__order", ".fraud-stop__call", ".fraud-stop__paper"]) expect(await aboveField(page, part), part).toBeGreaterThanOrEqual(0);
  const cancel = page.locator(".fraud-stop").last().getByRole("button", { name: "Отменить платёж" });
  await expect(cancel).toBeInViewport({ ratio: 1 });
  expect(await aboveField(page, ".fraud-stop .button--primary"), "кнопка отмены").toBeGreaterThanOrEqual(8);
  // «Почему так?» видна сразу, без прокрутки
  const why = page.locator(".why").last();
  await expect(why).toBeInViewport({ ratio: 1 });
  expect(await aboveField(page, ".why")).toBeGreaterThanOrEqual(8);
  // признаки — ниже листа: до последнего доезжает прокруткой, поле его не закрывает
  const signal = page.locator(".fraud-stop__signals li").last();
  await signal.scrollIntoViewIfNeeded();
  await expect(signal).toBeInViewport({ ratio: 1 });
  expect(await aboveField(page, ".fraud-stop__signals li"), "последний признак").toBeGreaterThanOrEqual(0);
});

test("паспорт платежа: у каждой строки есть ответ", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await go(page, "/documents");
  await page.locator("a[href^='/documents/doc']").first().click();
  await page.getByRole("link", { name: "Паспорт платежа" }).first().click();
  await page.locator(".passport__row").first().waitFor();
  const empty = await page.locator(".passport__row").evaluateAll((rows) => rows.filter((r) => !(r.querySelector("dd")?.textContent ?? "").trim()).map((r) => r.querySelector("dt")?.textContent));
  expect(empty).toEqual([]);
});

test("журнал запроса: имена операций не рвутся посередине, фильтр — одной строкой", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").first().waitFor();
  await page.getByRole("button", { name: /Журнал/ }).last().click();
  // на телефоне журнал — словами, таблица с именами операций — по «Показать как есть»
  const raw = page.getByRole("button", { name: "Показать как есть" });
  await page.locator(".journal__table tbody tr, .journal__item").first().waitFor();
  if (await raw.isVisible()) await raw.click();
  await page.locator(".journal__table tbody tr").first().waitFor();
  const broken = await page.locator(".journal__tool").evaluateAll((cells) =>
    cells
      .filter((el) => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return new Set(Array.from(range.getClientRects(), (r) => Math.round(r.top))).size > 1;
      })
      .map((el) => el.textContent),
  );
  expect(broken).toEqual([]);
  const rows = await page.locator(".journal__tools .segments__item").evaluateAll((items) => new Set(items.map((el) => Math.round(el.getBoundingClientRect().top))).size);
  expect(rows).toBe(1);
});

test("очередь подписи: «Подписать» на экране без прокрутки", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").first().waitFor();
  await go(page, "/sign");
  const sign = page.locator(".page4__card").getByRole("button", { name: "Подписать платёж" });
  await expect(sign).toBeVisible();
  const free = await sign.evaluate((el) => {
    const r = el.getBoundingClientRect();
    const field = document.querySelector(".askbar")!.getBoundingClientRect();
    return Math.round(field.top - r.bottom);
  });
  expect(free).toBeGreaterThanOrEqual(0);
});

test("разбор ошибки: значка нет, первым — что случилось, шаг остановки — коротко, проверка не повторяется", async ({ page, baseURL }, info) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 9000 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const block = page.locator(".error-block");
  // вид v7: на листе ошибки знаков нет; на телефоне первым стоит число — сколько не хватает, на компьютере — слова, что случилось
  if (info.project.name.includes("mobile")) await expect(block.locator(".error-block__sum")).toContainText("5 129,60");
  else {
    const what = block.locator(".error-block__what");
    await expect(what).toBeVisible();
    const [size, rest] = await block.evaluate((el) => {
      const px = (sel: string) => parseFloat(getComputedStyle(el.querySelector(sel)!).fontSize);
      return [px(".error-block__what"), px(".error-block__why")];
    });
    expect(size).toBeGreaterThan(rest);
  }
  await expect(block.locator("svg.duo").filter({ visible: true })).toHaveCount(0);
  await expect(page.locator("button.proc").last()).toHaveText(/^Остановился:/);
  await expect(page.locator("article.turn").last().locator(".checks")).toHaveCount(0);
});

test("короткая карточка подписи на компьютере показывает счёт получателя и поля с пометками", async ({ page, baseURL }, info) => {
  test.skip(info.project.name.includes("mobile"), "на телефоне — phone.spec.ts");
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const card = page.locator(".sign-card").first();
  await card.waitFor();
  await expect(card.locator('.fields__row[data-key="payee_iban"]')).toBeVisible();
  // вид v7: счёт стоит под именем получателя — целиком, а не первыми и последними цифрами
  await expect(card.locator('.fields__row[data-key="payee_iban"]').first()).toContainText("BY44 XUCB 3013 0000 0002 0001 0001");
  const bic = card.locator(".fields__row").filter({ hasText: "БИК" });
  await expect(bic).toBeHidden();
  await bic.evaluate((el) => el.setAttribute("data-changed", "true"));
  await expect(bic).toBeVisible();
});

test("«Ждут подписи»: число одно в колонке, на вкладке, в очереди и на главной — вместе с документом из разговора", async ({ page, baseURL }, info) => {
  const mobile = info.project.name.includes("mobile");
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").first().waitFor();
  // карточка документа открыта в разговоре — он всё равно ждёт подписи
  const badge = page.locator(mobile ? ".tabs3__badge" : ".side__sign .side__count");
  await expect(badge).toHaveText("2");
  await go(page, "/sign");
  await expect(badge).toHaveText("2");
  await expect(page.locator(".page4__head .count-badge")).toHaveText("2");
  await expect(page.locator(".page4 .rows4 .row4")).toHaveCount(2);
  await go(page, "/bank");
  await expect(page.locator(".tile--awaiting .count-badge")).toHaveText("2");
});

test("«Аналитика» на компьютере: имя в кольце не вылезает, месяцы с подписями — на первом экране", async ({ page, baseURL }, info) => {
  test.skip(info.project.name.includes("mobile"), "на телефоне — phone.spec.ts");
  await login(page, baseURL);
  await go(page, "/analytics");
  await page.locator(".columns__label").first().waitFor();
  const name = (await page.locator(".donut__name").boundingBox())!;
  const ring = (await page.locator(".donut__ring").boundingBox())!;
  expect(name.width).toBeLessThanOrEqual(ring.width * 0.62);
  const field = (await page.locator(".askbar").boundingBox())!;
  const label = (await page.locator(".columns__label").first().boundingBox())!;
  expect(label.y + label.height).toBeLessThanOrEqual(field.y);
});

// ---------- вид v7 «Лист»: экраны банка ----------

test("обзор — выписка листом: остаток, картина денег, пришло и ушло с числами, действия; срок рядом — пунктиром", async ({ page, baseURL }, info) => {
  const mobile = info.project.name.includes("mobile");
  await page.clock.setFixedTime(new Date("2026-11-25T10:00:00+03:00")); // «пришло больше, чем ушло» — про месяц: в новом месяце движений ещё нет
  await login(page, baseURL);
  await go(page, "/bank");
  const paper = page.locator(".b7-account");
  await expect(paper.getByRole("heading", { level: 2 })).toContainText("Выписка по счёту");
  await expect(paper.locator(".p7-amount__n")).toContainText(/\d+,\d{2}/);
  // «пришло больше, чем ушло» — только рядом с числами
  await expect(page.locator(".says").first()).toContainText(/пришло больше, чем ушло|ушло больше, чем пришло/);
  await expect(paper.locator(".p7-cell").filter({ hasText: "Пришло" })).toContainText(/\+\d/);
  await expect(paper.locator(".p7-cell").filter({ hasText: "Ушло" })).toContainText(/−\d/);
  // живая картина: у рисунка есть имя для чтения с экрана, высота 100–200, подпись события в поле рисунка
  const picture = paper.getByRole("img", { name: /^Остаток по дням/ });
  const field = (await picture.locator(".m7__field").boundingBox())!;
  expect(field.height).toBeGreaterThanOrEqual(90);
  expect(field.height).toBeLessThanOrEqual(200);
  for (const mark of await picture.locator(".m7__mark").all()) {
    const r = (await mark.boundingBox())!;
    expect(r.x).toBeGreaterThanOrEqual(field.x);
    expect(r.x + r.width).toBeLessThanOrEqual(field.x + field.width);
    expect(r.y).toBeGreaterThanOrEqual(field.y - 2);
  }
  // действия на карточке; главное — кнопкой во всю её ширину без полей, на первом экране
  for (const name of ["Заплатить", "Счёт по фото", "Выписка"]) await expect(paper.getByText(name, { exact: true })).toBeVisible();
  const pay = (await paper.getByRole("button", { name: "Заплатить" }).boundingBox())!;
  const sheet = (await paper.boundingBox())!;
  expect(sheet.width - pay.width).toBeLessThanOrEqual(80);
  expect(pay.height).toBeGreaterThanOrEqual(48);
  expect(sheet.y + sheet.height - pay.y - pay.height, "кнопка — внизу карточки").toBeLessThanOrEqual(40);
  expect(pay.y + pay.height).toBeLessThanOrEqual(mobile ? (await page.locator(".askbar").boundingBox())!.y : page.viewportSize()!.height);
  // срок из календаря — строкой с суммой; пунктира в виде v8 нет
  const due = page.locator(".b7-due");
  await expect(due).toContainText("875,00");
  expect(await due.evaluate((el) => getComputedStyle(el).borderTopStyle)).not.toBe("dashed");
});

test("на компьютере правые поля не уходят под поле помощника и не прокручиваются вбок", async ({ page, baseURL }, info) => {
  test.skip(info.project.name.includes("mobile"), "поля справа — на компьютере");
  await login(page, baseURL);
  for (const [width, height] of [[1152, 720], [1280, 800], [1440, 900], [1920, 1080]] as const) {
    await page.setViewportSize({ width, height });
    await go(page, "/bank");
    const right = page.locator(".b7__right");
    const r = (await right.boundingBox())!;
    const field = (await page.locator(".askbar").boundingBox())!;
    expect(r.y + r.height, `${width}: низ полей`).toBeLessThanOrEqual(field.y + 1);
    expect(await right.evaluate((el) => el.scrollWidth - el.clientWidth), `${width}: вбок`).toBeLessThanOrEqual(0);
    const sheet = (await page.locator(".b7-account").boundingBox())!;
    expect(sheet.x + sheet.width, `${width}: лист`).toBeLessThan(field.x);
  }
});

test("главная на компьютере: на полях справа между словами и полем ввода нет дыры; ничего не заходит на поле", async ({ page, baseURL }, info) => {
  test.skip(info.project.name.includes("mobile"), "поля справа — на компьютере");
  await login(page, baseURL);
  for (const [width, height] of [[1366, 640], [1280, 800], [1440, 900], [1920, 1080]] as const) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(400);
    const at = await page.evaluate(() => {
      const r = (sel: string) => Array.from(document.querySelectorAll<HTMLElement>(sel)).filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect());
      const bottom = Math.max(...r(".p7-hello .p7-line, .p7-moves li").map((x) => x.bottom));
      return { bottom, chips: r(".assistant__examples")[0].top, field: r(".composer__box").at(-1)!.bottom, go: r(".ph__go")[0].bottom };
    });
    expect(at.bottom, `${width}×${height}: слова не под подсказками`).toBeLessThanOrEqual(at.chips + 1);
    expect(at.chips - at.bottom, `${width}×${height}: дыра`).toBeLessThanOrEqual(height * 0.2);
    expect(at.field, `${width}×${height}: поле в окне`).toBeLessThanOrEqual(height);
    expect(at.go, `${width}×${height}: кнопка листа в окне`).toBeLessThanOrEqual(height);
  }
});

// ---------- слепая проверка «Листа» (work/design-v7/verdict-2.md): на каждую общую находку — проверка ----------

test("компьютер: верх листа на одной линии — главная, обзор, карточка и «стоп» в разговоре; обрывка линии у заголовка нет", async ({ page, baseURL }, info) => {
  test.skip(info.project.name.includes("mobile"), "на телефоне лист стоит под словами");
  await login(page, baseURL);
  const top = (sel: string) => page.locator(sel).filter({ visible: true }).first().evaluate((el) => Math.round(el.getBoundingClientRect().top));
  const line = (sel: string) => page.locator(sel).filter({ visible: true }).first().evaluate((el) => getComputedStyle(el, "::before").content);
  await page.waitForTimeout(900); // лист ложится на стол: мерим, когда он лёг
  const tops: Record<string, number> = { главная: await top(".ph__lead") };
  expect(await line(".p7-hello")).toBe("none");
  await go(page, "/bank");
  await page.locator(".b7-account .p7-amount__n").first().waitFor();
  await page.waitForTimeout(900);
  tops["обзор"] = await top(".b7-account");
  expect(await line(".says")).toBe("none");
  for (const [name, text, sheet] of [
    ["карточка", "Заплати Ковалёву 800 за аренду", ".sign-card"],
    ["стоп", "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт", ".fraud-stop"],
  ] as const) {
    await go(page, "/");
    const fresh = page.getByRole("button", { name: "Новый разговор" }).filter({ visible: true }).first();
    if (await fresh.count()) await fresh.click();
    await page.getByLabel("Сообщение помощнику").last().fill(text);
    await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
    await page.locator(sheet).first().waitFor();
    await page.waitForTimeout(800);
    tops[name] = await top(sheet);
  }
  const first = tops["главная"];
  expect(Object.entries(tops).filter(([, y]) => Math.abs(y - first) > 1), JSON.stringify(tops)).toEqual([]);
});

test("телефон: над полем ввода нет обрезка подсказки — она видна целиком или не видна; «ИИ-помощник» рядом с именем", async ({ page, baseURL }, info) => {
  test.skip(!info.project.name.includes("mobile"), "телефон");
  await login(page, baseURL);
  for (const width of [390, 360]) {
    await page.setViewportSize({ width, height: 844 });
    const role = page.locator(".mtop__role");
    await expect(role).toBeVisible();
    const box = (await role.boundingBox())!;
    const next = (await page.locator(".mtop .client-menu, .mtop .avatar").first().boundingBox())!;
    expect(box.x + box.width, `${width}: подпись не заходит на профиль`).toBeLessThanOrEqual(next.x);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".sign-card").first().waitFor();
  await page.waitForTimeout(800);
  const state = await page.locator(".replies").last().evaluate((el) => {
    const feed = el.closest(".assistant__scroll")!.getBoundingClientRect();
    const box = el.getBoundingClientRect();
    return { seen: Number(getComputedStyle(el).opacity) > 0, out: box.top >= feed.bottom, whole: box.bottom <= feed.bottom + 1 };
  });
  expect(state.out || state.whole || !state.seen, JSON.stringify(state)).toBe(true);
});

// ---------- итоговые снимки (Л, 01.12, 05:45): на каждую находку — проверка ----------

const PAY_IN = { a: "Заплати Ковалёву 800 за аренду", b: "Заплати 800 за аренду" } as const;
const SCAM = "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт";
const tell = async (page: Page, text: string) => {
  const before = await page.locator("article.turn").count();
  await page.getByLabel("Сообщение помощнику").last().fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
  await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 20_000 });
  await page.waitForTimeout(700);
};
const anew = async (page: Page) => {
  await go(page, "/");
  await page.getByRole("button", { name: "Новый разговор" }).filter({ visible: true }).first().click();
  await page.waitForTimeout(500);
};

for (const bank of ["a", "b"] as const) {
  test(`компьютер, банк ${bank}: «Недавние» — заголовок и целые строки либо ничего, профиль в окне`, async ({ page, baseURL }, info) => {
    test.skip(info.project.name.includes("mobile"), "колонка — на компьютере");
    test.setTimeout(180_000);
    if (bank === "b") await page.addInitScript(() => sessionStorage.setItem("hw.bank.v1", "b"));
    await login(page, baseURL);
    for (const text of ["Сколько у меня денег?", PAY_IN[bank], "Последние операции"]) {
      await tell(page, text);
      await anew(page);
    }
    let shown = 0;
    for (const [width, height] of [[1440, 900], [1440, 820], [1280, 720], [1366, 768], [1440, 1080], [1920, 1080]] as const) {
      await page.setViewportSize({ width, height });
      for (const route of ["/", "/bank"]) {
        await go(page, route);
        const seen = await page.evaluate(() => {
          const box = document.querySelector<HTMLElement>(".side__group--past")!;
          const rows = Array.from(box.querySelectorAll<HTMLElement>(".side__docs > li")).filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect());
          const title = box.querySelector<HTMLElement>(".side__title")!;
          const r = box.getBoundingClientRect();
          return {
            title: title.checkVisibility(),
            rows: rows.length,
            cut: rows.filter((x) => x.bottom > r.bottom + 0.5 || x.height < 20).length + (title.checkVisibility() && title.getBoundingClientRect().bottom > r.bottom + 0.5 ? 1 : 0),
            foot: document.querySelector(".side__foot")!.getBoundingClientRect().bottom <= innerHeight + 0.5,
          };
        });
        const where = `${width}×${height} ${route}: ${JSON.stringify(seen)}`;
        expect(seen.cut, where).toBe(0);
        expect(seen.title, where).toBe(seen.rows > 0);
        expect(seen.foot, where).toBe(true);
        shown += seen.rows;
      }
    }
    expect(shown, "на высоком окне прошлые разговоры видны").toBeGreaterThan(0);
  });

  test(`компьютер, банк ${bank}: пока ждут код, окно «телефон» не закрывает ссылки под ответом`, async ({ page, baseURL }, info) => {
    test.skip(info.project.name.includes("mobile"), "на телефоне SMS — над листом");
    test.setTimeout(120_000);
    if (bank === "b") await page.addInitScript(() => sessionStorage.setItem("hw.bank.v1", "b"));
    await login(page, baseURL);
    for (const [width, height] of [[1440, 900], [1366, 768], [1280, 800], [1920, 1080]] as const) {
      await page.setViewportSize({ width, height });
      await anew(page);
      await tell(page, PAY_IN[bank]);
      await page.locator(".sign-card").last().locator(".button--sign").first().click();
      await page.locator(".app4 > .phone[data-open='true'] .phone__code").last().waitFor();
      await page.waitForTimeout(700);
      const seen = await page.evaluate(() => {
        const p = document.querySelector(".app4 > .phone")!.getBoundingClientRect();
        const links = Array.from(document.querySelectorAll<HTMLElement>("article.turn:last-of-type .why__link")).filter((el) => el.checkVisibility());
        const sheet = document.querySelector("article.turn:last-of-type .sign-card")!.getBoundingClientRect();
        const over = (r: DOMRect) => r.left < p.right && p.left < r.right && r.top < p.bottom && p.top < r.bottom;
        return { links: links.length, over: links.filter((el) => over(el.getBoundingClientRect())).map((el) => el.textContent), sheet: over(sheet), phone: [Math.round(p.top), Math.round(p.bottom), Math.round(p.left), Math.round(p.right)], vh: innerHeight };
      });
      const where = `${width}×${height}: ${JSON.stringify(seen)}`;
      expect(seen.links, where).toBeGreaterThanOrEqual(2);
      expect(seen.over, where).toEqual([]);
      expect(seen.sheet, `${where}: окно не на листе`).toBe(false);
    }
  });

  test(`компьютер, банк ${bank}: на красном «стопе» знак банка — рисунок, а не пустой квадрат`, async ({ page, baseURL }, info) => {
    test.skip(info.project.name.includes("mobile"), "знак в колонке — на компьютере");
    if (bank === "b") await page.addInitScript(() => sessionStorage.setItem("hw.bank.v1", "b"));
    await login(page, baseURL);
    if (bank === "a") {
      await tell(page, SCAM);
      await page.locator(".fraud-stop").last().waitFor();
    } else {
      // в заглушке второго банка обмана нет: красный стол включаем той же меткой карточки, что ставит «стоп»
      await tell(page, PAY_IN.b);
      await page.locator(".conv > .turn:last-of-type .sign-card").last().evaluate((el) => el.setAttribute("data-stop-first", "true"));
    }
    await page.waitForTimeout(500);
    const mark = page.locator(".bank-switch__button :is(img, svg, .art4, .art, .bank-mark)").filter({ visible: true }).first();
    const shot = (await mark.screenshot()).toString("base64");
    // доля точек не цвета фона (угла): у рисунка — часть площади, у сплошного квадрата и у пустоты — ничего
    const light = await page.evaluate(async (data) => {
      const img = new Image();
      img.src = `data:image/png;base64,${data}`;
      await img.decode();
      const c = document.createElement("canvas");
      c.width = img.width;
      c.height = img.height;
      const g = c.getContext("2d")!;
      g.drawImage(img, 0, 0);
      const d = g.getImageData(0, 0, c.width, c.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - d[0]) + Math.abs(d[i + 1] - d[1]) + Math.abs(d[i + 2] - d[2]) > 40) n += 1;
      return n / (d.length / 4);
    }, shot);
    expect(light).toBeGreaterThan(0.08);
    expect(light).toBeLessThan(0.97);
  });
}
