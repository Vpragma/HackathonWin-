'use strict';
(() => {
const root = document.documentElement, app = document.getElementById('app');
const NB = String.fromCharCode(160), TH = NB, THIN = String.fromCharCode(0x202f), HY = String.fromCharCode(0x2011);
const BANK = { vezha: 'Вежа', brama: 'Брама' };
const svg = (w, box, body, cls = '') => `<svg class="${cls}" width="${w}" height="${w}" viewBox="${box}" fill="none" aria-hidden="true">${body}</svg>`;
// перо Писаря и знаки банков — контуры из apps/web/src/assets
const feather = (w = 26, cls = '') => svg(w, '20 20 88 88', '<path fill="currentColor" fill-rule="evenodd" d="M88 30c-22 4-40 20-48 44l-6 22 22-6c24-8 40-26 44-48zM76 60a6 6 0 1 1-12 0 6 6 0 0 1 12 0zM41.800 92 64 69.800 60.200 66 38 88.200z"/>', cls);
const tower = (w, cls = '') => svg(w, '14 14 100 100', '<path fill="currentColor" fill-rule="evenodd" d="M30 22h16v10h10V22h16v10h10V22h16v26a6 6 0 0 1-6 6h-5.700l5.700 58H74V92a10 10 0 0 0-20 0v20H36l5.700-58H36a6 6 0 0 1-6-6z"/>', cls);
const gate = (w, cls = '') => svg(w, '4 4 24 24', '<path fill="currentColor" d="M6.800 14.600a9.200 9.200 0 0 1 18.400 0h-4.300a4.900 4.900 0 0 0-9.800 0zM7.200 15.900h3.800v8.300H7.200zM21 15.900h3.800v8.300H21zM6 25.200h6.200v1.700H6zM19.800 25.200H26v1.700h-6.200z"/>', cls);
const bankSign = (w, cls) => (root.dataset.bank === 'brama' ? gate : tower)(w, cls);
const pen = (w = 24) => svg(w, '0 0 24 24', '<path stroke="currentColor" stroke-width="2.200" stroke-linecap="round" stroke-linejoin="round" d="M3 15c3-7 6-10 7.500-9s-3 9-1.500 10 4-5 5.500-4.500S14 16 16 16s2.500-1.500 5-1.500M3 20h18"/>');
const mic = svg(24, '0 0 24 24', '<rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor"/><path stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3"/>');
const back = svg(24, '0 0 24 24', '<path stroke="currentColor" stroke-width="2.200" stroke-linecap="round" stroke-linejoin="round" d="M14.500 5 7.500 12l7 7"/>');
const cross = svg(24, '0 0 24 24', '<path stroke="currentColor" stroke-width="2.200" stroke-linecap="round" d="M6 6l12 12M18 6 6 18"/>');
const half = svg(22, '0 0 24 24', '<circle cx="12" cy="12" r="8.500" stroke="currentColor" stroke-width="2"/><path fill="currentColor" d="M12 4a8 8 0 0 1 0 16z"/>');
const check = svg(24, '0 0 24 24', '<path stroke="currentColor" stroke-width="2.600" stroke-linecap="round" stroke-linejoin="round" d="m5 12.500 4.500 4.500L19 7.500"/>');
const shield = svg(72, '20 8 88 112', '<path fill="#fff" fill-rule="evenodd" d="M64 12l40 14v34c0 27-17 46-40 56-23-10-40-29-40-56V26zM58 42v30a6 6 0 0 0 12 0V42a6 6 0 0 0-12 0zm6 37a7 7 0 1 0 0 14 7 7 0 0 0 0-14z"/>');

const num = (r, k) => `<div class="num" role="img" aria-label="${r},${k} BYN"><span class="r">${r.replace(' ', THIN)}</span><span class="k"><i>,${k}</i><em>BYN</em></span></div>`;
const bankName = () => 'Банк' + NB + BANK[root.dataset.bank];

const top = (o = {}) => o.back
  ? `<header class="top"><button class="back" data-go="${o.back}" aria-label="Назад">${back}</button><b>${o.title}</b></header>`
  : `<header class="top">${feather(26)}<b>Писарь</b><button class="bank" data-do="bank">${bankName()}</button><button class="th" data-do="theme" aria-label="Сменить тему">${half}</button></header>`;
const bar = (ph = 'Скажите или напишите') => `<form class="bar"><input aria-label="${ph}" placeholder="${ph}"><button type="button" data-go="card" aria-label="Сказать голосом">${mic}</button></form>`;
const talk = (msgs, ph) => `<section class="talk"><div class="msgs">${msgs.map(([w, t]) => w === 'why' ? why() : w === 'me' ? `<p class="me">${t}</p>` : `<p class="pi">${feather(26)}<span>${t}</span></p>`).join('')}</div>${ph === null ? '' : bar(ph)}</section>`;
const D = {
  acc: ['bank', 'На счёте', `3${TH}870,40`],
  fszn: ['home', 'Взносы в ФСЗН', '875,00'],
  n57: ['n57', '№' + NB + '57 ООО «Белмебельторг»', `1${TH}251,20`],
  n58: ['card', '№' + NB + '58 ИП Ковалёв С. М.', '800,00'],
};
const deck = (ids, sel) => `<nav class="deck" aria-label="Остальные дела">${['n58', 'fszn', 'n57', 'acc'].filter(i => i !== 'n58' || sel === 'n58').map(i => `<button class="d d-${i}${i === sel ? ' sel' : ''}${ids.includes(i) ? ' ph t' + ids.indexOf(i) : ''}" data-go="${D[i][0]}"><span>${D[i][1]}</span><strong>${D[i][2]}</strong>${i === 'acc' ? bankSign(190, 'em') : ''}</button>`).join('')}</nav>`;
const doneW = () => `<div class="p-w strip">${feather(22)}Писарь</div>`;
const bankStrip = t => `<div class="strip">${bankSign(22)}<span>${t}</span></div>`;
const ASK = 'Заплати Ковалёву 800 за аренду';

const mid = h => `<div class="mid">${h}</div>`;
const why = () => `<div class="why"><h2>Как я это сделал</h2>${steps()}</div>`;
const who = (t, cls = '') => `<div class="who ${cls}">${feather(26)}<p class="say">${t}</p></div>`;
const cap = t => `<p class="cap">${t}</p>`;
const CODE_SAY = 'Код вводите сами, я его не вижу';

const S = {
  home: () => top() + deck(['acc', 'n57'], 'fszn') + mid(`<main class="doc"><div class="slice">
      ${who('Подготовлю, подпишете вы', 'lead')}
      <div class="sp"></div>${cap('Срок сегодня')}${num('875', '00')}<p class="name">Взносы в ФСЗН</p><div class="sp b"></div></div>
      <div class="route three"><button class="slab" data-go="card">${feather(26)}Подготовить платёж</button>
      <div class="strips"><div class="strip">${pen(22)}Вы</div>${bankStrip(bankName())}</div></div></main>`)
    + talk([['pi', 'Сегодня последний день взносов в ФСЗН. Подготовлю, подпишете вы.']]),

  card: () => top() + `<p class="ask">${ASK}</p>` + deck([], 'n58') + mid(`<main class="doc"><div class="slice">
      ${who('Подготовил. Остаток, получателя и повтор проверил.')}
      <div class="sp"></div>${cap('Платёжное поручение №' + NB + '58')}${num('800', '00')}
      <p class="name">ИП Ковалёв С.${NB}М. <small>••${NB}0001</small></p><p class="for">Аренда помещения по договору №${NB}12${HY}А за${NB}ноябрь${NB}2026</p>
      <p class="facts"><span>Комиссия <b>0,00</b></span><span>Останется <b>3${TH}070,40</b></span></p><div class="sp b"></div></div>
      <div class="route">${doneW()}<button class="slab" data-go="sign">${pen(26)}Подписать<i class="ln"></i></button>${bankStrip('<span class="wd">Исполнит </span>' + bankName())}</div></main>
      <div class="acts"><button data-go="question">Изменить</button><button data-do="how">Как я это сделал</button></div>`)
    + talk([['me', ASK], ['pi', 'Подготовил. Остаток, получателя и повтор проверил.'], ['why']]),

  n57: () => top() + deck(['acc'], 'n57') + mid(`<main class="doc"><div class="slice">
      ${who('Подготовил, ждёт вашей подписи')}
      <div class="sp"></div>${cap('Платёжное поручение №' + NB + '57')}${num('1 251', '20')}<p class="name">ООО «Белмебельторг»</p><div class="sp b"></div></div>
      <div class="route">${doneW()}<button class="slab" data-go="sign">${pen(26)}Подписать<i class="ln"></i></button>${bankStrip('<span class="wd">Исполнит </span>' + bankName())}</div></main>`)
    + talk([['pi', 'Подготовил, ждёт вашей подписи.']]),

  question: () => top() + `<p class="ask">Переведи деньги</p>` + deck([], 'q') + mid(`<main class="doc gray"><div class="slice">
      ${who('Перевод, сумму спрошу дальше')}
      <div class="hole"><i></i><i></i><i></i><i class="s"></i><i class="s"></i></div>
      <div class="sp"></div><h1 class="q">Кому перевести?</h1></div>
      <div class="opts"><button class="opt" data-go="card">ООО «Белмебельторг»<small>УНП 991000031</small></button>
      <button class="opt" data-go="card">ИП Ковалёв С. М.<small>УНП 991000029</small></button></div></main>`)
    + talk([['me', 'Переведи деньги'], ['pi', 'Перевод, сумму спрошу дальше.']], 'Другому — скажите имя'),

  sign: () => top({ back: 'card', title: 'Подпись' }) + deck([], 'n58') + mid(`<main class="doc"><div class="slice">
      ${who(CODE_SAY)}
      <div class="sp"></div>${cap('Платёжное поручение №' + NB + '58')}${num('800', '00')}
      <p class="name">ИП Ковалёв С.${NB}М. <small>••${NB}0001</small></p><p class="for">Аренда помещения по договору №${NB}12${HY}А за${NB}ноябрь${NB}2026</p><div class="sp b"></div></div>
      <label class="code"><span class="l">Код из SMS<span>до 10:05</span></span><span class="cells">${'<i></i>'.repeat(6)}</span><input id="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" aria-label="Код из SMS, шесть цифр"></label>
      <div class="route">${doneW()}<button class="slab" data-do="sign">${pen(26)}Подписать 800,00${NB}BYN</button>${bankStrip('<span class="wd">Исполнит </span>' + bankName())}</div></main>
      <div class="kbd" aria-hidden="true">${'123456789'.split('').map(x => `<b>${x}</b>`).join('')}<b class="n"></b><b>0</b><b class="n">⌫</b></div>`)
    + talk([['pi', CODE_SAY + '.']], null),

  stop: () => top() + deck([], '') + `<section class="panel"><main class="halt">${shield}<h1>Положите трубку</h1>
      <p class="big">Банк никогда не просит переводить на${NB}безопасный счёт</p>
      <ul><li>Вас торопят по телефону</li><li>В назначении «безопасный счёт»</li></ul></main>
      <div class="side"><div class="doc red"><div class="slice"><span>№${NB}59 ИП Ковалёв С.${NB}М.</span><b>300,00${NB}BYN</b></div>
      <div class="route"><button class="slab" data-go="home">Отменить платёж</button><button class="slab">Позвонить в банк</button></div></div>
      <button class="anyway">Всё равно продолжить</button></div></section>`,

  bank: () => top() + deck(['n57'], 'acc') + mid(`<main class="doc bankcard"><div class="slice">${bankSign(300, 'sign')}
      <div class="sp"></div>${cap('Доступно')}${num('3 870', '40')}</div>
      <div class="two"><button class="slab" data-go="question">Заплатить</button><button class="slab">Выписка</button></div></main>
      <p class="says">${feather(26)}Пришло больше, чем ушло</p>
      <div class="ops">${[[bankName(), '24.11', '−45,00'], ['Эквайринг', '24.11', `+1${TH}240,00`], ['Северный двор', '21.11', `+2${TH}300,00`], ['Ковалёв', '28.10', '−800,00']]
        .map(o => `<div class="op"><small>${o[1]}</small><b>${o[0]}</b><span class="s${o[2][0] === '+' ? ' in' : ''}">${o[2]}</span></div>`).join('')}</div>`)
    + talk([['pi', 'Пришло больше, чем ушло.']]),
};

const HOW = ['Нашёл получателя: ИП Ковалёв С. М., УНП 991000029', `Проверил остаток: 3${TH}870,40 BYN`, 'Проверил повтор: в ноябре такого платежа нет', 'Заполнил поручение № 58. Подписать не могу: это делаете вы'];
const steps = () => `<ol>${HOW.map(h => `<li>${h}</li>`).join('')}</ol>`;
const sheet = () => `<div class="sheet" id="sheet"><div role="dialog" aria-label="Как я это сделал"><h2>Как я это сделал<button class="x" data-do="close" aria-label="Закрыть">${cross}</button></h2>${steps()}</div></div>`;

// главное число занимает всю ширину карточки; не выше отведённого места
function fit() {
  document.querySelectorAll('.num').forEach(n => {
    const p = n.parentElement, cs = getComputedStyle(p);
    const w = p.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    n.style.fontSize = '100px';
    const k = 100 * w / n.offsetWidth * .985;
    const max = parseFloat(cs.getPropertyValue('--nmax')) || 400;
    n.style.fontSize = Math.min(k, max).toFixed(1) + 'px';
    // не влезает по высоте (низкое окно, клавиатура) — число уступает, слова остаются
    const last = p.lastElementChild, pb = parseFloat(cs.paddingBottom);
    for (let g = 60; g && last.getBoundingClientRect().bottom > p.getBoundingClientRect().bottom - pb + 1 && parseFloat(n.style.fontSize) > 56; g--) n.style.fontSize = parseFloat(n.style.fontSize) - 4 + 'px';
  });
}
const query = new URLSearchParams(location.search);
function show(s) {
  s = S[s] ? s : 'home';
  document.body.className = s + (query.has('kb') && s === 'sign' ? ' kb' : '');
  document.body.classList.toggle('cont', app.dataset.screen === 'card' && s === 'sign');
  app.dataset.screen = s;
  app.innerHTML = S[s]() + (s === 'card' ? sheet() : '');
  const c = document.getElementById('code');
  if (c) {
    const draw = () => app.querySelectorAll('.cells i').forEach((i, n) => { i.textContent = c.value[n] || ''; i.className = n <= c.value.length ? 'on' : ''; });
    c.addEventListener('input', () => { c.value = c.value.replace(/\D/g, ''); draw(); });
    c.value = query.get('code') || ''; draw();
  }
  fit();
}
function signed() {
  const d = app.querySelector('.doc');
  d.classList.add('whole');
  app.querySelector('.code').innerHTML = `<svg class="ink" viewBox="0 0 320 70" width="100%" height="102" fill="none"><path pathLength="1" d="M22 48C40 8 62 2 64 18S44 58 56 56s22-34 34-34-8 30 4 30 18-26 28-26-6 24 6 24 16-18 28-18 4 16 20 16 40-10 110-14" stroke="currentColor" stroke-width="4" stroke-linecap="round"/></svg>`;
  d.querySelector('.slab').innerHTML = check + 'Подписано вами';
  const wd = d.querySelector('.wd'); if (wd) wd.textContent = 'Исполняет ';
  d.querySelector('.say').textContent = 'Подписали вы, дальше банк';
  if (query.has('hold')) return;
  setTimeout(() => d.classList.add('gone'), 1100);
  setTimeout(() => { location.hash = 'n57'; }, 1380);
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-go],[data-do]'); if (!b) return;
  if (b.dataset.go) { location.hash = b.dataset.go; return; }
  const a = b.dataset.do, sh = document.getElementById('sheet');
  if (a === 'theme') root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
  if (a === 'bank') { root.dataset.bank = root.dataset.bank === 'vezha' ? 'brama' : 'vezha'; show(app.dataset.screen); }
  if (a === 'how') sh.classList.add('open');
  if (a === 'close') sh.classList.remove('open');
  if (a === 'sign') { const c = document.getElementById('code'); if (c && c.value.length === 6) signed(); else if (c) c.focus(); }
});
document.addEventListener('submit', e => {
  e.preventDefault();
  const v = e.target.querySelector('input').value.toLowerCase();
  location.hash = /безопасн/.test(v) ? 'stop' : /\d/.test(v) ? 'card' : 'question';
});
// листание стопки большим пальцем
const PILE = ['home', 'n57', 'bank'];
let x0 = null;
addEventListener('touchstart', e => { x0 = e.target.closest('.doc') ? e.touches[0].clientX : null; }, { passive: true });
addEventListener('touchend', e => {
  const dx = x0 === null ? 0 : e.changedTouches[0].clientX - x0, i = PILE.indexOf(app.dataset.screen);
  if (i < 0 || Math.abs(dx) < 60) return;
  location.hash = PILE[(i + (dx < 0 ? 1 : PILE.length - 1)) % PILE.length];
}, { passive: true });
addEventListener('keydown', e => { if (e.key === 'Escape') document.getElementById('sheet')?.classList.remove('open'); });
addEventListener('hashchange', () => show(location.hash.slice(1)));
addEventListener('resize', fit);
if (query.get('theme')) root.dataset.theme = query.get('theme');
if (query.get('bank')) root.dataset.bank = query.get('bank');
show(location.hash.slice(1));
document.fonts.addEventListener('loadingdone', () => requestAnimationFrame(fit));
document.fonts.ready.then(fit);
Promise.all([document.fonts.load('760 100px Onest', '8'), document.fonts.load('760 24px Onest', 'Я')]).then(fit);
})();
