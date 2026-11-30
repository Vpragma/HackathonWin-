// Съёмка и проверки направления В. Запуск из apps/web: node ../../work/screens/v7/directions/c/shoot.mjs [фильтр]
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
const here = path.dirname(fileURLToPath(import.meta.url));
const web = path.resolve(here, '../../../../../apps/web');
const { chromium } = createRequire(pathToFileURL(path.join(web, 'package.json')))('@playwright/test');
const only = process.argv[2] ? new RegExp(process.argv[2]) : /./;
const page0 = pathToFileURL(path.join(here, 'index.html')).href;

const jobs = [];
for (const theme of ['dark', 'light']) {
  for (const [name, p] of [['home', ''], ['card', ''], ['question', ''], ['sign', '&code=482913'], ['sign-keyboard', '&kb=1&code=4829'], ['stop', ''], ['bank', ''], ['sign-done', '&done=1']]) {
    const scr = name.startsWith('sign') ? 'sign' : name;
    jobs.push({ f: `${name}-phone-${theme}`, w: 390, h: 844, u: `?screen=${scr}&theme=${theme}${p}` });
    if (name !== 'sign-keyboard') jobs.push({ f: `${name}-desktop-${theme}`, w: 1440, h: 900, u: `?screen=${scr}&theme=${theme}${name === 'sign' ? '&code=4829' : p}` });
  }
  for (const s of ['home', 'card']) jobs.push({ f: `${s}-b-phone-${theme}`, w: 390, h: 844, u: `?screen=${s}&theme=${theme}&bank=brama` });
}
// сверх набора: окно Telegram и крайние ширины — только проверки и отдельные снимки
for (const s of ['home', 'card', 'question', 'sign', 'stop', 'bank'])
  for (const [w, h] of [[390, 664], [360, 740], [430, 932]]) jobs.push({ f: `${s}-${w}x${h}-dark`, w, h, u: `?screen=${s}&theme=dark`, extra: true });

const CHECK = fs.readFileSync(path.join(here, 'check.js'), 'utf8') + ';CHECK()';

const browser = await chromium.launch({ channel: 'msedge' });
const pages = {}; let fails = 0; const log = [];
for (const j of jobs.filter(x => only.test(x.f))) {
  const k = j.w < 600 ? 2 : 1;
  const p = pages[k] ||= await (await browser.newContext({ deviceScaleFactor: k, reducedMotion: 'reduce' })).newPage();
  await p.setViewportSize({ width: j.w, height: j.h });
  await p.goto(page0 + j.u); await p.evaluate(() => document.fonts.ready); await p.waitForTimeout(40);
  const r = await p.evaluate(CHECK);
  fails += r.bad.length;
  log.push(`${r.bad.length ? 'ОШ' : 'ok'} ${j.f}: слов ${r.words}, нажатий ${r.acts}, контраст ≥ ${r.min}, кегли ${r.sizes.join('/')}` + r.bad.map(b => '\n     ' + b).join(''));
  await p.screenshot({ path: path.join(here, j.extra ? 'shots/extra' : 'shots', j.f + '.png') });
}
await browser.close();
fs.mkdirSync(path.join(here, 'shots'), { recursive: true });
if (!process.argv[2]) fs.writeFileSync(path.join(here, 'shots/checks.txt'), log.join('\n') + '\n');
console.log(log.join('\n')); console.log(fails ? `ошибок ${fails}` : 'все проверки пройдены');
process.exit(fails ? 1 : 0);
