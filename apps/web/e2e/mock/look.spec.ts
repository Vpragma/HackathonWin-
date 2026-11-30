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
      marks: document.documentElement.getAttributeNames().filter((n) => !["lang", "data-theme", "data-face"].includes(n)),
      theme: document.documentElement.dataset.theme,
    };
  });
}

test("старые параметры адреса и сохранённый выбор вида ничего не меняют", async ({ page, baseURL }, info) => {
  const theme = info.project.name.endsWith("light") ? "light" : "dark";
  await page.goto(`${baseURL}/login?theme=${theme}`);
  const clean = await look(page);
  expect(clean.marks).toEqual([]);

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

/** Края того, что человек видит колонкой: страница раздела или разговор, и поле помощника под ней. */
const edges = (page: Page) =>
  page.evaluate(() => {
    const seen = (sel: string) => Array.from(document.querySelectorAll<HTMLElement>(sel)).filter((el) => el.checkVisibility() && el.getBoundingClientRect().width > 0);
    const column = seen(".app4__scroll .page, .app4__scroll .page4, .app4__scroll .home2, .app4__scroll .turn__reply, .app4__scroll .otiles")[0]?.getBoundingClientRect();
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
    if (e.field && e.column && (Math.abs(e.field[0] - e.column[0]) > 1 || Math.abs(e.field[1] - e.column[1]) > 1)) bad.push(`${name}: поле ${e.field.slice(0, 2)} не по колонке ${e.column}`);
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

test("кнопки трёх видов: залитая, тональная, текстом — одной высоты и скругления, без рамок", async ({ page, baseURL }) => {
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
          return { text: (el.textContent ?? "").trim().slice(0, 30), kind, radius: st.borderTopLeftRadius, border: st.borderTopWidth, height: Math.round(el.getBoundingClientRect().height) };
        }),
    );
    for (const b of found) {
      if (!b.kind) bad.add(`${where}: «${b.text}» — не одного из трёх видов`);
      if (!["14px", "12px"].includes(b.radius)) bad.add(`${where}: «${b.text}» — скругление ${b.radius}`);
      if (b.border !== "0px") bad.add(`${where}: «${b.text}» — рамка ${b.border}`);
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
  const mark = () => page.locator(".hello .assistant-mark__pic").evaluate((el) => getComputedStyle(el).backgroundImage);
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

test("пузырь по тексту: справа от самой длинной строки нет лишней пустоты", async ({ page, baseURL }) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".fraud-stop").first().waitFor();
  await page.waitForTimeout(400);
  const gap = await page.locator(".turn__text").last().evaluate((el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const rects = Array.from(range.getClientRects()).filter((r) => r.width > 0);
    const box = el.getBoundingClientRect();
    return { left: Math.min(...rects.map((r) => r.left)) - box.left, right: box.right - Math.max(...rects.map((r) => r.right)) };
  });
  expect(Math.abs(gap.right - gap.left), JSON.stringify(gap)).toBeLessThanOrEqual(4);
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

test("крупные суммы набраны одинаково: цифры с копейками одним размером, код валюты — вдвое мельче", async ({ page, baseURL }) => {
  test.setTimeout(90_000);
  await login(page, baseURL);
  const bad = new Set<string>();
  let seen = 0;
  const collect = async (where: string) => {
    const found = await page.evaluate(() => {
      const out: { text: string; big: boolean; ratio: number }[] = [];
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
      else if (Math.abs(m.ratio - 0.5) > 0.02) bad.add(`${where}: у «${m.text}» код валюты ${m.ratio}`);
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
    const field = document.querySelector(".assistant__composer")!.getBoundingClientRect();
    return last ? Math.round(field.top - last.getBoundingClientRect().bottom) : null;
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
  await go(page, "/");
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
      // под меню и над профилем, а не в самом низу колонки
      const [menu, foot, top] = await Promise.all([
        page.locator(".side__nav").evaluate((el) => el.getBoundingClientRect().bottom),
        page.locator(".side__foot").evaluate((el) => el.getBoundingClientRect().top),
        link.evaluate((el) => el.getBoundingClientRect().top),
      ]);
      expect(top, route).toBeGreaterThanOrEqual(menu - 1);
      expect(top, route).toBeLessThan(foot);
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
    if (mobile) expect(await page.locator(".assistant-mark").filter({ visible: true }).count(), `${route}: перо`).toBe(1);
  }
  // на главной помощник говорит то, что заметил по датам
  await go(page, "/");
  await expect(page.locator(".p7-hello .p7-voice")).toContainText(/ФСЗН|подписи|подпись/);
  if (mobile) expect(await page.locator(".assistant-mark").filter({ visible: true }).count(), "главная: перо").toBe(1);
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
  const off = await page.locator(".quick6__tile").evaluateAll((tiles) =>
    tiles.map((tile) => Math.abs(tile.querySelector(".duo")!.getBoundingClientRect().left - tile.querySelector(".quick6__label")!.getBoundingClientRect().left)).filter((x) => x > 2),
  );
  expect(off).toEqual([]);
});

test("карточка обмана на телефоне — целиком на экране вместе со строкой «Почему так?», опасное действие — текстом", async ({ page, baseURL }, info) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator(".fraud-stop").first().waitFor();
  await page.waitForTimeout(500);
  await expect(page.getByRole("button", { name: "Всё равно продолжить" })).toHaveClass(/button--text/);
  await expect(page.locator("button.proc").last()).toHaveText(/Остановил/);
  if (!info.project.name.includes("mobile")) return;
  expect(await aboveField(page, ".fraud-stop")).toBeGreaterThanOrEqual(0);
  expect(await aboveField(page, ".why")).toBeGreaterThanOrEqual(8);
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

test("разбор ошибки: предмет вместо значка в круге, шаг остановки — коротко, проверка не повторяется", async ({ page, baseURL }, info) => {
  await login(page, baseURL);
  await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 9000 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const block = page.locator(".error-block");
  // на компьютере — свой знак «о чём беда» (двухтоновый, второй проход v6), на телефоне первым стоит число: сколько не хватает
  if (info.project.name.includes("mobile")) await expect(block.locator(".error-block__sum")).toContainText("5 129,60");
  else {
    await expect(block.locator(".error-block__art")).toBeVisible();
    expect(await block.locator(".error-block__art").evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgba(0, 0, 0, 0)"); // без круга под ним
  }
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
