import { expect, test, type Page } from "@playwright/test";

/**
 * Любой экран от 320 до 2560 px (пункт 7.10, docs/12): телефон, планшет, ноутбук, MacBook, монитор; 1152 и 960 —
 * это 1440 при масштабе браузера 125 % и 150 %. На каждом размере и экране:
 * — нет горизонтальной прокрутки ни у страницы, ни у основной области;
 * — кнопки и ссылки не перекрыты другими элементами (то, что ушло под шапку или нижнее меню при прокрутке, — не в счёт);
 * — на телефоне и планшете у кнопок есть место для пальца: не меньше 24 px (WCAG 2.5.8), пункты нижнего меню — 44 px.
 */

const SIZES: { name: string; width: number; height: number }[] = [
  { name: "телефон 320", width: 320, height: 568 },
  { name: "телефон 390", width: 390, height: 844 },
  { name: "планшет 768", width: 768, height: 1024 },
  { name: "1440 при масштабе 150 %", width: 960, height: 600 },
  { name: "1440 при масштабе 125 %", width: 1152, height: 720 },
  { name: "ноутбук 1366", width: 1366, height: 768 },
  { name: "MacBook 1440", width: 1440, height: 900 },
  { name: "монитор 1920", width: 1920, height: 1080 },
  { name: "монитор 2560", width: 2560, height: 1440 },
];

const ROUTES = ["/", "/assistant", "/documents", "/statement", "/analytics", "/products", "/capabilities"];

async function go(page: Page, to: string) {
  // переход внутри приложения: данные заглушки живут в памяти страницы, перезагрузка их сбросит
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(500);
}

type Problem = string;

async function layoutProblems(page: Page, touch: boolean): Promise<Problem[]> {
  return page.evaluate((touchCheck) => {
    const out: string[] = [];
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const doc = document.documentElement;
    if (doc.scrollWidth > vw + 1) out.push(`страница шире окна: ${doc.scrollWidth} > ${vw}`);
    const main = document.querySelector<HTMLElement>(".app__main");
    if (main && main.scrollWidth > main.clientWidth + 1) out.push(`основная область прокручивается вбок: ${main.scrollWidth} > ${main.clientWidth}`);

    // шапка и нижнее меню: то, что под ними при прокрутке, — не перекрытие
    const bars = Array.from(document.querySelectorAll<HTMLElement>("header, nav, [role='navigation']"))
      .filter((b) => ["fixed", "sticky"].includes(getComputedStyle(b).position))
      .map((b) => b.getBoundingClientRect());
    const underBar = (x: number, y: number) => bars.some((r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom);

    const name = (el: Element) => (el.getAttribute("aria-label") || el.textContent || el.tagName).trim().replace(/\s+/g, " ").slice(0, 40);
    const items = Array.from(document.querySelectorAll<HTMLElement>("button, a[href], [role='button'], input, select, textarea"));
    for (const el of items) {
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
      const r = el.getBoundingClientRect();
      // невидимые для глаза элементы (visually-hidden: поле выбора файла под скрепкой, подписи для читалок) — не в счёт:
      // их обрезает clip, даже когда общее правило для полей даёт им ширину
      const style = getComputedStyle(el);
      if (r.width <= 2 || r.height <= 2 || style.clip === "rect(0px, 0px, 0px, 0px)" || el.classList.contains("visually-hidden")) continue;
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      if (cx < 0 || cy < 0 || cx > vw || cy > vh) continue;
      // обрезано прокручиваемым или скрывающим предком (ряд подсказок, который листается вбок) — не в счёт
      let clipped = false;
      for (let p = el.parentElement; p; p = p.parentElement) {
        const st = getComputedStyle(p);
        if (st.overflowX !== "visible" || st.overflowY !== "visible") {
          const pr = p.getBoundingClientRect();
          if (cx < pr.left || cx > pr.right || cy < pr.top || cy > pr.bottom) {
            clipped = true;
            break;
          }
        }
      }
      if (clipped) continue;
      const inBar = el.closest("header, nav, [role='navigation']");
      if (!inBar && underBar(cx, cy)) continue;
      const hit = document.elementFromPoint(cx, cy);
      if (hit && !el.contains(hit) && !hit.contains(el)) out.push(`«${name(el)}» перекрыт элементом «${name(hit)}»`);
      if (touchCheck && el.tagName === "BUTTON" && Math.min(r.width, r.height) < 24) out.push(`кнопка «${name(el)}» меньше 24 px: ${Math.round(r.width)}×${Math.round(r.height)}`);
    }
    if (touchCheck) {
      for (const tab of Array.from(document.querySelectorAll<HTMLElement>(".tabbar a"))) {
        const r = tab.getBoundingClientRect();
        if (r.height > 0 && r.height < 44) out.push(`пункт нижнего меню «${name(tab)}» ниже 44 px: ${Math.round(r.height)}`);
      }
    }
    return out;
  }, touch);
}

for (const size of SIZES) {
  test(`экраны без прокрутки вбок и перекрытий: ${size.name}`, async ({ page }, info) => {
    test.skip(info.project.name !== "desktop", "размеры задаёт сам тест: одного проекта достаточно");
    await page.setViewportSize({ width: size.width, height: size.height });
    await page.goto("/login");
    await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
    await page.waitForURL(/\/$/);
    const problems: string[] = [];
    for (const route of ROUTES) {
      await go(page, route);
      for (const p of await layoutProblems(page, size.width < 1024)) problems.push(`${route}: ${p}`);
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });
}
