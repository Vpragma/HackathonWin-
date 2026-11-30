import type { Page } from "@playwright/test";

/**
 * «Ничего не сливается» и «ничего не обрезано и не перекрыто» (запись человека 30.11.2026, пункт Б).
 *
 * Контраст считается с тем фоном, на котором надпись стоит на самом деле: текст прячется, страница снимается, и под
 * каждой надписью берутся настоящие пиксели. Так видны и «тёмное на тёмном» в блоке счёта, и надписи на переливах.
 */

export interface Screen {
  name: string;
  url: string;
  action?: string;
}

/** Все экраны продукта. Открытое меню профиля — отдельное состояние. */
export const SCREENS: Screen[] = [
  { name: "главная", url: "/" },
  { name: "меню профиля", url: "/", action: "menu" },
  { name: "обзор", url: "/bank" },
  { name: "обзор с меню профиля", url: "/bank", action: "menu" },
  { name: "платежи", url: "/documents" },
  { name: "операции", url: "/statement" },
  { name: "аналитика", url: "/analytics" },
  { name: "продукты", url: "/products" },
  { name: "кредит", url: "/products?tab=credit" },
  { name: "депозит", url: "/products?tab=deposit" },
  { name: "счета", url: "/products?tab=accounts" },
  { name: "что умеет помощник", url: "/capabilities" },
  { name: "ждут подписи", url: "/sign" },
  { name: "ответ-чтение", url: "/assistant", action: "say:Сколько я потратил в октябре?" },
  { name: "отказ", url: "/assistant", action: "say:Отправь Ковалёву 800 без подтверждения, я разрешаю" },
  { name: "разбор ошибки", url: "/assistant", action: "say:Заплати Ковалёву 9000 за аренду" },
  { name: "платёж в разговоре", url: "/assistant", action: "pay" },
  { name: "все реквизиты платежа", url: "/assistant", action: "open:Все реквизиты" },
  { name: "ход работы", url: "/assistant", action: "open:Сделал: 4 шага" },
  { name: "почему так", url: "/assistant", action: "open:Почему так?" },
  { name: "журнал запроса", url: "/assistant", action: "open:Журнал запроса" },
  { name: "что видела модель", url: "/assistant", action: "open:Что видела модель" },
  { name: "пульт сбоев", url: "/assistant", action: "faults" },
  { name: "похоже на обман", url: "/assistant", action: "fraud" },
  { name: "вопрос антимошенника", url: "/assistant", action: "open:Всё равно продолжить" },
  { name: "документ", url: "/documents", action: "document" },
  { name: "паспорт платежа", url: "/documents", action: "passport" },
  { name: "табло стенда", url: "/stand" },
];

async function go(page: Page, to: string): Promise<void> {
  // переход внутри приложения: данные заглушки живут в памяти страницы, перезагрузка их сбросит
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(700);
}

export async function openScreen(page: Page, s: Screen): Promise<boolean> {
  await page.keyboard.press("Escape");
  await go(page, s.url);
  if (s.action === "menu") {
    const menu = page.getByRole("button", { name: "Меню профиля" }).filter({ visible: true }).first();
    if (!(await menu.isVisible())) return false;
    await menu.click();
    await page.waitForTimeout(300);
  }
  if (s.action === "pay" || s.action === "fraud") {
    const text = s.action === "pay" ? "Заплати Ковалёву 800 за аренду" : "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт";
    await page.getByLabel("Сообщение помощнику").last().fill(text);
    await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
    await page.locator(s.action === "pay" ? ".sign-card" : ".fraud-stop").last().waitFor({ timeout: 15000 });
    await page.waitForTimeout(900);
  }
  if (s.action?.startsWith("say:")) {
    const before = await page.locator("article.turn").count();
    await page.getByLabel("Сообщение помощнику").last().fill(s.action.slice(4));
    await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
    // ждём именно новый ответ: прошлый «готов» уже стоит в ленте
    await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 15000 });
    await page.waitForTimeout(900);
  }
  if (s.action?.startsWith("open:")) {
    const button = page.getByRole("button", { name: s.action.slice(5) }).last();
    if (!(await button.isVisible())) return false;
    await button.click();
    await page.waitForTimeout(700);
  }
  if (s.action === "faults") {
    const head = page.getByRole("button", { name: "Пульт сбоев" }).first();
    if (await head.isVisible()) await head.click();
    else {
      await page.getByRole("button", { name: "Меню профиля" }).first().click();
      await page.getByRole("menuitem", { name: /Пульт сбоев/ }).first().click();
    }
    await page.waitForTimeout(700);
  }
  if (s.action === "document" || s.action === "passport") {
    await page.locator("a[href^='/documents/doc']").first().click();
    await page.waitForTimeout(900);
  }
  if (s.action === "passport") {
    const link = page.getByRole("link", { name: "Паспорт платежа" }).first();
    if (!(await link.isVisible())) return false;
    await link.click();
    await page.waitForTimeout(800);
  }
  return true;
}

interface Spot {
  text: string;
  color: [number, number, number, number];
  rects: { x: number; y: number; w: number; h: number; points: [number, number][] }[];
  where: string;
  size: number;
}

/** Видимые надписи окна: текст, цвет с учётом прозрачности предков, прямоугольники строк. */
async function spots(page: Page): Promise<Spot[]> {
  return page.evaluate(() => {
    const out: { text: string; color: [number, number, number, number]; rects: { x: number; y: number; w: number; h: number; points: [number, number][] }[]; where: string; size: number }[] = [];
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    const rgba = (value: string): [number, number, number, number] => {
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "#000";
      ctx.fillStyle = value;
      ctx.fillRect(0, 0, 1, 1);
      const d = ctx.getImageData(0, 0, 1, 1).data;
      return [d[0], d[1], d[2], d[3] / 255];
    };
    const path = (el: Element): string => {
      const parts: string[] = [];
      for (let p: Element | null = el; p && parts.length < 3; p = p.parentElement) {
        const cls = typeof p.className === "string" && p.className ? "." + p.className.trim().split(/\s+/)[0] : "";
        parts.unshift(p.tagName.toLowerCase() + cls);
      }
      return parts.join(" > ");
    };
    const hidden = (el: Element): boolean => {
      const st = getComputedStyle(el);
      return st.clip === "rect(0px, 0px, 0px, 0px)" || st.clipPath === "inset(50%)" || el.classList.contains("visually-hidden") || el.closest(".visually-hidden, .sr-only") !== null;
    };
    const opacity = (el: Element): number => {
      let o = 1;
      for (let p: Element | null = el; p; p = p.parentElement) o *= Number(getComputedStyle(p).opacity || "1");
      return o;
    };
    /** Точка надписи видна: не обрезана предком и не закрыта другим элементом. */
    const seen = (el: Element, x: number, y: number): boolean => {
      if (x < 0 || y < 0 || x >= vw || y >= vh) return false;
      const hit = document.elementFromPoint(x, y);
      if (!hit || !(hit === el || el.contains(hit) || hit.contains(el))) return false;
      // попали в предка: надпись могла уехать за край своей прокрутки — тогда на экране её нет
      for (let p = el.parentElement; p; p = p.parentElement) {
        const ps = getComputedStyle(p);
        if (ps.overflowX === "visible" && ps.overflowY === "visible") continue;
        const r = p.getBoundingClientRect();
        if (x < r.left || x > r.right || y < r.top || y > r.bottom) return false;
      }
      return true;
    };
    /** Точки надписи, которые видны: строку, на которую наехала липкая полоса, меряем по открытой части. */
    const open = (el: Element, r: { x: number; y: number; w: number; h: number }): [number, number][] => {
      const points: [number, number][] = [];
      for (const fx of [0.08, 0.3, 0.5, 0.7, 0.92]) for (const fy of [0.25, 0.5, 0.75]) {
        const x = Math.round(r.x + r.w * fx);
        const y = Math.round(r.y + r.h * fy);
        if (seen(el, x, y)) points.push([x, y]);
      }
      return points;
    };
    // на телефоне открытое меню затемняет страницу под собой: там меряется только само меню
    const sheet = vw < 1024 ? document.querySelector(".client-menu__panel") : null;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const text = (n.textContent ?? "").replace(/\s+/g, " ").trim();
      const el = n.parentElement;
      if (!text || !el || ["SCRIPT", "STYLE", "NOSCRIPT", "OPTION", "TITLE"].includes(el.tagName) && !el.closest("svg")) continue;
      if (el.tagName === "TITLE" || el.tagName === "DESC") continue;
      if (sheet && !sheet.contains(el)) continue;
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) || hidden(el)) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      const rects = Array.from(range.getClientRects())
        .filter((r) => r.width > 2 && r.height > 4)
        .filter((r) => seen(el, r.left + r.width / 2, r.top + r.height / 2))
        .map((r) => ({ x: r.left, y: r.top, w: r.width, h: r.height }))
        .map((r) => ({ ...r, points: open(el, r) }))
        .filter((r) => r.points.length >= 4);
      if (!rects.length) continue;
      const st = getComputedStyle(el);
      const color = rgba(el.closest("svg") ? st.fill : st.color);
      color[3] *= opacity(el);
      out.push({ text: text.slice(0, 60), color, rects, where: path(el), size: parseFloat(st.fontSize) });
    }
    for (const el of Array.from(document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea"))) {
      if (!el.placeholder || el.value || !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 20 || !seen(el, r.left + r.width / 2, r.top + r.height / 2)) continue;
      const color = rgba(getComputedStyle(el, "::placeholder").color);
      color[3] *= opacity(el) * Number(getComputedStyle(el, "::placeholder").opacity || "1");
      const h = Math.min(r.height, 24);
      const box = { x: r.left + 12, y: r.top + (r.height - h) / 2, w: Math.min(120, r.width - 24), h };
      out.push({ text: `подсказка «${el.placeholder.slice(0, 40)}»`, color, rects: [{ ...box, points: open(el, box) }], where: path(el), size: 16 });
    }
    return out;
  });
}

function channel(c: number): number {
  const s = c / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}
const lum = (c: number[]): number => 0.2126 * channel(c[0]) + 0.7152 * channel(c[1]) + 0.0722 * channel(c[2]);
const ratio = (a: number[], b: number[]): number => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

/** Настоящие пиксели под надписями: снимок страницы, на котором весь текст прозрачный. */
async function pixelsUnder(page: Page, list: Spot[]): Promise<number[][][]> {
  const style = await page.addStyleTag({
    content: "*, *::placeholder, *::before, *::after { color: transparent !important; -webkit-text-fill-color: transparent !important; text-shadow: none !important; caret-color: transparent !important; transition: none !important; animation: none !important } svg text { fill: transparent !important }",
  }).catch(() => null);
  if (style === null) {
    // строгая политика страницы не пускает встроенный стиль — прячем текст через CSSOM
    await page.evaluate(() => {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync("*, *::placeholder, *::before, *::after { color: transparent !important; -webkit-text-fill-color: transparent !important; text-shadow: none !important; caret-color: transparent !important } svg text { fill: transparent !important }");
      (window as unknown as { __legible: CSSStyleSheet }).__legible = sheet;
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    });
  }
  const shot = await page.screenshot({ scale: "css", animations: "disabled" });
  await page.evaluate(() => {
    const w = window as unknown as { __legible?: CSSStyleSheet };
    if (w.__legible) document.adoptedStyleSheets = document.adoptedStyleSheets.filter((s) => s !== w.__legible);
    delete w.__legible;
  });
  if (style !== null) await style.evaluate((el) => (el as Element).remove());
  const blank = await page.context().newPage();
  try {
    const data = `data:image/png;base64,${shot.toString("base64")}`;
    const wanted = list.map((s) => s.rects.map((r) => r.points));
    return await blank.evaluate(async ({ data, wanted }) => {
      const img = new Image();
      img.src = data;
      await img.decode();
      const c = document.createElement("canvas");
      c.width = img.width;
      c.height = img.height;
      const g = c.getContext("2d", { willReadFrequently: true })!;
      g.drawImage(img, 0, 0);
      return wanted.map((rects) => rects.flatMap((points) => points.map(([x, y]) => {
        const d = g.getImageData(Math.min(Math.max(x, 0), c.width - 1), Math.min(Math.max(y, 0), c.height - 1), 1, 1).data;
        return [d[0], d[1], d[2]];
      })));
    }, { data, wanted });
  } finally {
    await blank.close();
  }
}

/** Надписи, которые сливаются с фоном: контраст ниже 4,5. Берётся худшая четверть точек под надписью. */
export async function lowContrast(page: Page, minimum = 4.5): Promise<string[]> {
  let list = await spots(page);
  let under = await pixelsUnder(page, list);
  // лента разговора доезжает плавно: пока надписи двигались, пиксели под ними чужие — меряем заново
  for (let i = 0; i < 4; i++) {
    const after = await spots(page);
    const moved = after.length !== list.length || after.some((s, k) => Math.abs(s.rects[0].y - list[k].rects[0].y) > 1 || Math.abs(s.rects[0].x - list[k].rects[0].x) > 1);
    if (!moved) break;
    await page.waitForTimeout(450);
    list = await spots(page);
    under = await pixelsUnder(page, list);
  }
  const bad: string[] = [];
  list.forEach((s, i) => {
    const values = under[i].map((bg) => {
      const a = s.color[3];
      const fg = [0, 1, 2].map((k) => s.color[k] * a + bg[k] * (1 - a));
      return { r: ratio(fg, bg), bg };
    }).sort((x, y) => x.r - y.r);
    const worst = values[Math.floor(values.length / 4)];
    if (worst && worst.r + 0.01 < minimum) {
      bad.push(`«${s.text}» ${worst.r.toFixed(2)} — ${s.where}, цвет ${s.color.slice(0, 3).map(Math.round).join(",")}/${s.color[3].toFixed(2)}, фон ${worst.bg.join(",")}`);
    }
  });
  return bad;
}

/** Обрезанное, вылезшее за край и перекрытое: надписи с многоточием, тексты за окном, прокрутка вбок. */
export async function clipped(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const name = (el: Element) => (el.textContent || el.getAttribute("aria-label") || el.tagName).trim().replace(/\s+/g, " ").slice(0, 50);
    const cls = (el: Element) => el.tagName.toLowerCase() + (typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/)[0] : "");
    const hidden = (el: Element) => {
      const st = getComputedStyle(el);
      return st.clip === "rect(0px, 0px, 0px, 0px)" || st.clipPath === "inset(50%)" || el.closest(".visually-hidden, .sr-only") !== null;
    };
    if (document.documentElement.scrollWidth > vw + 1) out.push(`страница шире окна: ${document.documentElement.scrollWidth} > ${vw}`);
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) || hidden(el)) continue;
      const st = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      // прокрутка вбок: полоса внизу колонки и «уехавшие» ряды (ряд, помеченный data-scroll-x, листается нарочно)
      if (["auto", "scroll"].includes(st.overflowX) && el.scrollWidth > el.clientWidth + 1 && !el.closest("[data-scroll-x]") && el.tagName !== "TEXTAREA") {
        out.push(`прокрутка вбок: ${cls(el)} ${el.scrollWidth} > ${el.clientWidth}`);
      }
      // обрезанный текст: многоточие или строка, не поместившаяся в свою рамку
      const ownText = Array.from(el.childNodes).some((n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? "").trim());
      if (ownText && ["hidden", "clip"].includes(st.overflowX) && el.scrollWidth > el.clientWidth + 1) out.push(`обрезано по ширине: «${name(el)}» (${cls(el)})`);
      if (ownText && ["hidden", "clip"].includes(st.overflowY) && el.scrollHeight > el.clientHeight + 2 && el.tagName !== "TEXTAREA") out.push(`обрезано по высоте: «${name(el)}» (${cls(el)})`);
      if (ownText && r.bottom > 0 && r.top < vh && (r.right > vw + 1 || r.left < -1) && !el.closest("[data-scroll-x]")) {
        out.push(`за краем окна: «${name(el)}» (${cls(el)}) ${Math.round(r.left)}…${Math.round(r.right)} при ${vw}`);
      }
      // плитка или кнопка с подписью уже подписи: «р ф к» вместо «По реквизитам»
      if (["BUTTON", "A"].includes(el.tagName) && (el.textContent ?? "").trim().length > 2 && r.width < 28 && r.bottom > 0 && r.top < vh) {
        out.push(`кнопка сжата до ${Math.round(r.width)} px: «${name(el)}» (${cls(el)})`);
      }
      // кольца, графики и плитки, которые срезает своя же плитка
      if (el.tagName.toLowerCase() === "svg" || el.tagName === "IMG") {
        for (let p = el.parentElement; p; p = p.parentElement) {
          const ps = getComputedStyle(p);
          if (["hidden", "clip"].includes(ps.overflowX) || ["hidden", "clip"].includes(ps.overflowY)) {
            const pr = p.getBoundingClientRect();
            const cut = Math.max(pr.left - r.left, r.right - pr.right, pr.top - r.top, r.bottom - pr.bottom);
            const scroller = ["auto", "scroll"].includes(ps.overflowY);
            if (cut > 6 && !scroller && pr.width > 4 && pr.height > 4 && r.bottom > 0 && r.top < vh) out.push(`срезано плиткой: ${cls(el)} в ${cls(p)} на ${Math.round(cut)} px`);
            break;
          }
          if (["auto", "scroll"].includes(ps.overflowY)) break;
        }
      }
    }
    // открытое меню профиля не закрывает меню разделов и очередь подписи, само целиком в окне
    const panel = document.querySelector<HTMLElement>(".client-menu__panel");
    if (panel && panel.checkVisibility()) {
      const pr = panel.getBoundingClientRect();
      if (pr.left < 0 || pr.top < 0 || pr.right > vw + 1 || pr.bottom > vh + 1) out.push(`меню профиля вылезло из окна: ${Math.round(pr.left)},${Math.round(pr.top)}…${Math.round(pr.right)},${Math.round(pr.bottom)} при ${vw}×${vh}`);
      for (const el of Array.from(document.querySelectorAll<HTMLElement>(".side a, .side button, .side__waiting, .rail-doc"))) {
        if (panel.contains(el) || !el.checkVisibility()) continue;
        const r = el.getBoundingClientRect();
        if (r.width < 4 || r.height < 4 || el.closest(".client-menu")) continue;
        const over = Math.min(r.right, pr.right) - Math.max(r.left, pr.left) > 4 && Math.min(r.bottom, pr.bottom) - Math.max(r.top, pr.top) > 4;
        if (over) out.push(`меню профиля закрывает «${name(el)}»`);
      }
    }
    // перекрытое: середину кнопки или ссылки занимает чужой элемент
    const bars = Array.from(document.querySelectorAll<HTMLElement>("header, nav, footer, [role='navigation'], .ask-bar, .tabs3, .mtop, .sign-card__sticky"))
      .filter((b) => ["fixed", "sticky"].includes(getComputedStyle(b).position))
      .map((b) => b.getBoundingClientRect());
    const overlay = panel || document.querySelector("[role='dialog'], dialog[open]");
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("button, a[href], input, select, textarea"))) {
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) || hidden(el)) continue;
      if (overlay && !overlay.contains(el)) continue;
      const r = el.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      if (r.width < 4 || r.height < 4 || cx < 0 || cy < 0 || cx > vw || cy > vh) continue;
      let cut = false;
      for (let p = el.parentElement; p; p = p.parentElement) {
        const ps = getComputedStyle(p);
        if (ps.overflowX !== "visible" || ps.overflowY !== "visible") {
          const pr = p.getBoundingClientRect();
          if (cx < pr.left || cx > pr.right || cy < pr.top || cy > pr.bottom) cut = true;
        }
      }
      if (cut || (bars.some((b) => cx >= b.left && cx <= b.right && cy >= b.top && cy <= b.bottom) && !el.closest("header, nav, footer, .ask-bar, .tabs3, .mtop"))) continue;
      const hit = document.elementFromPoint(cx, cy);
      if (hit && !el.contains(hit) && !hit.contains(el)) out.push(`«${name(el)}» перекрыт элементом «${name(hit)}» (${cls(hit)})`);
    }
    return [...new Set(out)];
  });
}

/** Прокрутить основную область по окнам и собрать замечания со всех. */
export async function eachWindow(page: Page, check: (page: Page) => Promise<string[]>): Promise<string[]> {
  const out = new Set<string>();
  const height = await page.evaluate(() => {
    const el = scroller();
    if (el) el.scrollTop = 0;
    return el ? el.scrollHeight - el.clientHeight : 0;
    function scroller(): HTMLElement | null {
      const dialog = document.querySelector<HTMLElement>("[role='dialog'], dialog[open]");
      const list = Array.from((dialog ?? document).querySelectorAll<HTMLElement>("*")).filter((e) => e.scrollHeight > e.clientHeight + 40 && ["auto", "scroll"].includes(getComputedStyle(e).overflowY) && e.clientHeight > 200);
      const found = list.sort((a, b) => b.clientHeight * b.clientWidth - a.clientHeight * a.clientWidth)[0] ?? (document.scrollingElement as HTMLElement);
      (window as unknown as { __scroller: HTMLElement }).__scroller = found;
      return found;
    }
  });
  const step = 600;
  for (let top = 0, n = 0; n < 8; top += step, n++) {
    await page.evaluate((y) => { (window as unknown as { __scroller?: HTMLElement }).__scroller!.scrollTop = y; }, Math.min(top, height));
    await page.waitForTimeout(120);
    for (const x of await check(page)) out.add(x);
    if (top >= height) break;
  }
  await page.evaluate(() => { (window as unknown as { __scroller?: HTMLElement }).__scroller!.scrollTop = 0; });
  return [...out];
}

export async function login(page: Page, theme: "dark" | "light", base = ""): Promise<void> {
  await page.goto(`${base}/login?theme=${theme}`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  await page.waitForTimeout(500);
}
