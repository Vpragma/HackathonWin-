// Снимки и проверки. Запуск: node shoot.mjs [часть имени] — Edge через playwright-core из apps/web, страница открывается с диска.
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
const here = path.dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(pathToFileURL(path.resolve(here, '../../../../../apps/web/package.json')))('playwright-core');
const page0 = pathToFileURL(path.join(here, 'index.html')).href;
const shots = path.join(here, 'shots'); fs.mkdirSync(shots, { recursive: true });
const filter = process.argv[2] || '';
const ALL = ['home', 'card', 'question', 'sign', 'stop', 'bank'];
const list = [];
for (const t of ['dark', 'light']) {
  for (const s of ALL) for (const d of ['phone', 'desktop']) list.push([s, d, t, s, 'vezha']);
  list.push(['sign-keyboard', 'phone', t, 'sign', 'vezha', '&kb=1&code=4820']);
  list.push(['home-b', 'phone', t, 'home', 'brama'], ['card-b', 'phone', t, 'card', 'brama']);
}
// добавочные: окно Telegram 390×664, узкий и широкий телефон, подписано, лист «Как я это сделал»
list.push(...ALL.map(s => [s, 'small', 'dark', s, 'vezha']), ...ALL.map(s => [s, 'w360', 'light', s, 'vezha']), ...ALL.map(s => [s, 'w430', 'dark', s, 'vezha']));
list.push(['sign-done', 'phone', 'dark', 'sign', 'vezha', '&code=482016&hold=1'], ['how', 'phone', 'dark', 'card', 'vezha'], ['n57', 'phone', 'dark', 'n57', 'vezha']);
const SIZE = { phone: [390, 844, 2], small: [390, 664, 1], w360: [360, 740, 1], w430: [430, 932, 1], desktop: [1440, 900, 1] };
const browser = await chromium.launch({ channel: 'msedge' });
const bad = [], facts = [];
for (const [name, dev, theme, screen, bank, extra = ''] of list) {
  const id = `${name}-${dev}-${theme}`; if (filter && !id.includes(filter)) continue;
  const [w, h, dpr] = SIZE[dev];
  const p = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: dpr, reducedMotion: 'reduce' });
  p.on('pageerror', e => bad.push(`${id}: ${e.message}`));
  await p.goto(`${page0}?theme=${theme}&bank=${bank}${extra}#${screen}`);
  await p.evaluate(() => document.fonts.ready); await p.waitForTimeout(250);
  if (name === 'sign-done') { await p.evaluate(() => document.querySelector('[data-do=sign]').click()); await p.waitForTimeout(600); }
  if (name === 'how') { await p.evaluate(() => document.querySelector('[data-do=how]').click()); await p.waitForTimeout(200); }
  if ((dev !== 'w360' && dev !== 'w430') || process.env.SHOOT_ALL) await p.screenshot({ path: path.join(shots, id + '.png') });
  const r = await p.evaluate(check, { name, dev });
  bad.push(...r.bad.map(x => `${id}: ${x}`));
  if (dev === 'phone' || dev === 'desktop') facts.push(`${id}: слов ${r.words}, нажать ${r.taps}, крупнейшее ${r.max}, второе ${r.second}`);
  await p.close();
}
await browser.close();

function check({ name, dev }) {
  const bad = [], W = innerWidth, H = innerHeight;
  const vis = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden'; };
  const label = e => (e.textContent || e.getAttribute('aria-label') || String(e.className)).trim().slice(0, 28);
  if (document.documentElement.scrollWidth > W) bad.push('горизонтальная прокрутка');
  const kb = document.querySelector('.kb .kbd'), bottom = kb ? kb.getBoundingClientRect().top : H;
  const all = [...document.querySelectorAll('body *')].filter(vis), open = document.querySelector('.sheet.open');
  const rgb = s => { const m = (s.match(/[\d.]+/g) || [0, 0, 0, 0]).map(Number); return m.length < 4 ? [...m, 1] : m; };
  const lum = c => { const f = c.slice(0, 3).map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
  const bgOf = e => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c[3] > .9) return c; } return [0, 0, 0, 1]; };
  const sizes = new Map(), texts = []; let words = 0;
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (tw.nextNode()) {
    const n = tw.currentNode, e = n.parentElement;
    if (!n.data.trim() || e.closest('script,style,.kbd') || !vis(e) || (open && !e.closest('.sheet'))) continue;
    const rg = document.createRange(); rg.selectNodeContents(n); const r = rg.getBoundingClientRect(); if (!r.width) continue;
    const big = e.closest('.num');
    if (r.left < -1 || r.right > W + 1 || (!big && (r.top < -1 || r.bottom > bottom + 1))) bad.push(`за краем: «${label(e)}» ${[r.left, r.top, r.right, r.bottom].map(Math.round)}`);
    if (!big) for (let q = e; q && q !== document.body; q = q.parentElement) if (getComputedStyle(q).overflow !== 'visible') { const b = q.getBoundingClientRect(); if (r.right > b.right + 1 || r.bottom > b.bottom + 1 || r.top < b.top - 1) { bad.push(`обрезано: «${label(e)}»`); break; } }
    const cs = getComputedStyle(e), fs = parseFloat(cs.fontSize);
    const L1 = lum(rgb(cs.color)), L2 = lum(bgOf(e)), k = (Math.max(L1, L2) + .05) / (Math.min(L1, L2) + .05);
    if (k < (fs >= 24 ? 3 : 4.5)) bad.push(`контраст ${k.toFixed(1)}: «${label(e)}»`);
    if (fs < 13) bad.push(`кегль ${fs}: «${label(e)}»`);
    if (big && !e.matches('.r')) continue;
    sizes.set(Math.round(fs), label(e)); words += n.data.trim().split(/\s+/).filter(x => /[\p{L}\d]/u.test(x)).length;
    texts.push([e, r]);
  }
  // крупное число: ни за край карточки, ни на соседний текст (по высоте цифр)
  document.querySelectorAll('.num').forEach(n => { const a = n.getBoundingClientRect(), b = n.parentElement.getBoundingClientRect(); if (a.right > b.right - 8 || a.top < b.top || a.bottom > b.bottom) bad.push('число вышло из карточки'); for (const [e, r] of texts) if (!n.contains(e) && Math.min(a.right, r.right) - Math.max(a.left, r.left) > 2 && Math.min(a.bottom, r.bottom) - Math.max(a.top, r.top) > 4) bad.push(`число на тексте «${label(e)}»`); });
  for (let a = 0; a < texts.length; a++) for (let b = a + 1; b < texts.length; b++) {
    const [ea, A] = texts[a], [eb, B] = texts[b]; if (ea.contains(eb) || eb.contains(ea) || ea.closest('.num') || eb.closest('.num')) continue;
    if (Math.min(A.right, B.right) - Math.max(A.left, B.left) > 2 && Math.min(A.bottom, B.bottom) - Math.max(A.top, B.top) > 5) bad.push(`наложение: «${label(ea)}» и «${label(eb)}»`);
  }
  const tap = all.filter(e => e.matches('button,input,a') && (!open || e.closest('.sheet')));
  tap.forEach(e => { const r = e.getBoundingClientRect(); if (r.width < 44 || r.height < 44) bad.push(`касание ${Math.round(r.width)}×${Math.round(r.height)}: «${label(e)}»`); });
  const main = all.filter(e => e.matches('.slab') && getComputedStyle(e).backgroundColor === 'rgb(255, 255, 255)');
  if (!['question', 'sign-done', 'how'].includes(name) && main.length !== 1) bad.push(`главных кнопок ${main.length}`);
  if (main[0]) {
    const r = main[0].getBoundingClientRect();
    if (r.height < 52) bad.push('главная ниже 52');
    if (r.bottom > bottom) bad.push('главная кнопка перекрыта');
    if (dev === 'phone' && !['sign-keyboard', 'bank'].includes(name) && (r.top + r.height / 2) / H < .55) bad.push('главная выше нижних 45 %');
  }
  if (name !== 'stop') all.forEach(e => { const cs = getComputedStyle(e); for (const c of [rgb(cs.backgroundColor), rgb(cs.color)]) if (c[3] > .5 && c[0] > 150 && c[1] < 60 && c[2] < 60) bad.push(`красное: «${label(e)}»`); });
  const s = [...sizes.keys()].sort((a, b) => b - a);
  return { bad: [...new Set(bad)], words, taps: tap.length, max: `${s[0]} «${sizes.get(s[0])}»`, second: `${s[1]} «${sizes.get(s[1])}»` };
}
console.log(facts.join('\n')); console.log(bad.length ? '\nЗАМЕЧАНИЯ\n' + bad.join('\n') : '\nЗамечаний нет');
process.exitCode = bad.length ? 1 : 0;
