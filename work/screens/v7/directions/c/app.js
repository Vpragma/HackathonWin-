/* Направление В «Черта». Статическая страница: шесть экранов, одна черта, пять её состояний. */
const q = new URLSearchParams(location.search);
const S = {
  screen: q.get('screen') || 'home',
  theme: q.get('theme') || 'dark',
  bank: q.get('bank') || 'vezha',
  kb: q.get('kb') === '1',
  code: q.get('code') || '',
  done: q.get('done') === '1',
};
const BANK = { vezha: { name: 'Вежа', loc: 'Банке Вежа' }, brama: { name: 'Брама', loc: 'Банке Брама' } };
const root = document.documentElement;
const app = document.getElementById('app');
const desk = () => innerWidth >= 1100;
const calm = matchMedia('(prefers-reduced-motion: reduce)');

/* ---------- мелочи разметки ---------- */
const NB = ' ', TH = String.fromCharCode(160);
const sp = s => s.replace(/(\d) (?=\d{3})/g, `$1${TH}`);
const sum = (s, cls = '') => {
  const [r, k] = sp(s).split(',');
  return `<span class="sum ${cls}${r.length > 5 ? ' long' : ''}"><b>${r}</b><i>,${k}</i><em>BYN</em></span>`;
};
const amt = (s, cls = '') => `<span class="amt ${cls}">${sp(s)}</span>`;
const pen = `<svg class="pen" viewBox="30 26 62 74" aria-hidden="true"><path d="M88 30c-22 4-40 20-48 44l-6 22 22-6c24-8 40-26 44-48z" fill="currentColor"/><path class="slit" d="M40 90l26-26"/></svg>`;
const ico = {
  mic: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3"/></svg>',
  back: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>',
  down: '<svg class="chev" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5L6 8l3.500-3.500"/></svg>',
  close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>',
};
const row = (t, body, cls = '') => `<div class="row ${cls}"><time>${t}</time><div class="what">${body}</div></div>`;
const op = (t, name, s, cls = '') =>
  `<div class="row op ${cls}"><time>${t}</time><div class="what"><span class="name">${name}</span>${amt(s, s[0] === '+' ? 'in' : '')}</div></div>`;
const you = (t, text) => row(t, `<div class="who">Вы</div><p>${text}</p>`, 'say you');
const pisar = (t, text, cls = '') => row(t, `<div class="who">${pen}Писарь</div><p class="${cls}">${text}</p>`, 'say pisar');
const wait = (t, name, s, go) => `<button class="row op task" data-go="${go}"><time>${t}</time><span class="what"><span class="name">${name}</span>${amt(s)}</span></button>`;
const pairs = list => `<dl class="pairs">${list.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;

const head = () => `
  <header class="head">
    <button class="where" data-sheet="menu" aria-label="Писарь в ${BANK[S.bank].loc}, выбрать банк и тему">
      <span class="date">25${NB}ноября</span>
      <span class="sub">${pen}Писарь в${NB}${BANK[S.bank].loc.replace(' ', NB)}${ico.down}</span>
    </button>
    <div class="bal">${sum('3 870,40')}<span class="sub">на счёте</span></div>
  </header>`;
const headBack = t => `<header class="head short"><button class="icon" data-go="card" aria-label="Назад к платежу">${ico.back}</button><span class="title">${t}</span></header>`;
const field = ph => `<form class="field" onsubmit="return false"><input type="text" placeholder="${ph}" aria-label="${ph}"><button type="button" class="icon" aria-label="Сказать голосом">${ico.mic}</button></form>`;
const how = `<button class="link how" data-sheet="how">Как я это сделал</button>`;

/* ---------- экраны: шесть клеток, половина над чертой, половина под ---------- */
const tasks = cur => `<div class="side tasks"><h2>Ждёт вас: <span>${cur === 'card' ? 3 : 2}</span></h2>
  ${cur === 'card' ? `<button class="task cur" data-go="card"><time>№ 58</time><span class="name">Ковалёв</span>${amt('800,00')}</button>` : ''}
  <button class="task ${cur === 'home' ? 'cur' : ''}" data-go="home"><time>25.11</time><span class="name">Взносы в ФСЗН</span>${amt('875,00')}</button>
  <button class="task" data-go="bank"><time>№ 57</time><span class="name">Белмебельторг</span>${amt('1 251,20')}</button></div>`;
const reqs58 = `<div class="side"><h2>Поручение № 58</h2>${pairs([['Дата', '25.11.2026'], ['Получатель', 'ИП Ковалёв С. М.'], ['УНП', '991000029'], ['Счёт', '•• 0001'], ['Комиссия', '0,00'], ['Останется', sp('3 070,40')]])}</div>`;
const steps = `<div class="side"><h2>Как я это сделал</h2><ol class="steps">
  <li><time>10:00</time>Проверил остаток</li><li><time>10:00</time>Проверил получателя</li><li><time>10:00</time>Проверил повтор</li></ol></div>`;

const SCREENS = {
  home: () => ({
    line: 'whole',
    ca: `${op('21.11', 'Северный двор', '+2 300,00', 'far')}${op('24.11', 'Эквайринг', '+1 240,00', 'mid')}${op('24.11', 'Банк ' + BANK[S.bank].name, '−45,00', 'mid')}
         ${pisar('09:40', 'Сегодня последний день взносов в&nbsp;ФСЗН', 'big')}`,
    ra: `<div class="side"><h2>Пришло больше, чем ушло</h2>${pairs([['21.11 Северный двор', amt('+2 300,00', 'in')], ['24.11 Эквайринг', amt('+1 240,00', 'in')], ['24.11 Банк Вежа', amt('−45,00')]]).replace('Банк Вежа', 'Банк ' + BANK[S.bank].name)}</div>`,
    cb: `<h2 class="onl">Ждёт вас: <span class="n">2</span></h2>
      <div class="rec">${row('25.11', `${sum('875,00', 'hero')}<h1>Взносы в&nbsp;ФСЗН</h1>`)}</div>
      <button class="main" data-go="card">Подготовить платёж</button>
      ${wait('№ 57', 'Белмебельторг', '1 251,20', 'bank')}`,
    rb: `<div class="side"><h2>Взносы в ФСЗН</h2>${pairs([['Срок', '25.11.2026'], ['Комиссия', '0,00'], ['Останется', sp('2 995,40')]])}</div>`,
    foot: field('Скажите или напишите'),
  }),
  card: () => ({
    line: 'whole',
    ca: `${you('10:00', 'Заплати Ковалёву 800 за&nbsp;аренду')}
         ${pisar('10:00', 'Готово. Проверил остаток, получателя и&nbsp;повтор', 'big')}${row('', how, 'act')}`,
    ra: steps,
    cb: `<h2 class="onl">Подписываете вы</h2>
      <div class="rec">${row('№ 58', `${sum('800,00', 'hero')}<h1>ИП Ковалёв С. М. <span class="acc">•• 0001</span></h1>
        <p class="why">Аренда помещения по договору №&nbsp;12-А за ноябрь 2026</p>
        ${pairs([['Комиссия', '0,00'], ['Останется', sp('3 070,40')]])}`)}</div>
      <button class="main" data-go="sign">Подписать</button>
      <button class="link edit">Изменить</button>`,
    rb: reqs58,
    foot: field('Скажите или напишите'),
  }),
  question: () => ({
    line: 'open',
    ca: `${op('21.11', 'Северный двор', '+2 300,00', 'far')}${op('24.11', 'Эквайринг', '+1 240,00', 'mid')}${op('24.11', 'Банк ' + BANK[S.bank].name, '−45,00', 'mid')}
         ${you('10:00', 'Переведи деньги')}${pisar('10:00', 'Кому перевести?', 'ask')}`,
    ra: `<div class="side"><h2>Что уже понял</h2>${pairs([['Дело', 'Перевод'], ['Сумму', 'спрошу дальше']])}</div>`,
    cb: `      <div class="opts">
        <button class="row opt" data-go="card"><time><i class="ring"></i></time><span class="what"><b>ООО «Белмебельторг»</b><small>УНП 991000031</small></span></button>
        <button class="row opt" data-go="card"><time><i class="ring"></i></time><span class="what"><b>ИП Ковалёв С. М.</b><small>УНП 991000029</small></span></button>
      </div>`,
    rb: `<div class="side"><h2>Поручение</h2>${pairs([['Получатель', '<span class="hole"></span>'], ['Сумма', '<span class="hole"></span>'], ['Назначение', '<span class="hole"></span>']])}</div>`,
    foot: field('Другому — напишите имя'),
  }),
  sign: () => S.done ? ({
    line: 'signed',
    ca: `${you('10:00', 'Заплати Ковалёву 800 за&nbsp;аренду')}${pisar('10:00', 'Подготовил')}
         <div class="row op crossed"><time>10:02</time><div class="what"><span class="name">Подписано вами · Ковалёв</span>${amt('−800,00')}</div></div>
         <div class="inkroom"></div>`,
    ra: steps,
    cb: `<div class="rec after">${row('', `<h1>Исполняет банк</h1><p class="why">Останется ${sp('3 070,40')} BYN</p>`)}</div>
      <h2 class="onl">Ждёт вас: <span class="n">2</span></h2>
      ${wait('25.11', 'Взносы в ФСЗН', '875,00', 'home')}${wait('№ 57', 'Белмебельторг', '1 251,20', 'bank')}`,
    rb: reqs58, foot: field('Скажите или напишите'),
  }) : ({
    line: 'code', solo: true,
    head: headBack(`Подпись в ${BANK[S.bank].loc.replace(' ', NB)}`),
    ca: `${you('10:00', 'Заплати Ковалёву 800 за&nbsp;аренду')}${pisar('10:00', 'Подготовил. Подписываете вы')}
      <div class="codebox"><label for="code">Код из SMS до 10:05</label>
      <div class="digits" aria-hidden="true">${[0, 1, 2, 3, 4, 5].map(i => `<span>${S.code[i] || ''}</span>`).join('')}</div>
      <input id="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" value="${S.code}" aria-label="Код из SMS, шесть цифр"></div>`,
    ra: steps,
    cb: `<div class="rec">${row('№ 58', `${sum('800,00', 'hero')}<h1>ИП Ковалёв С. М. <span class="acc">•• 0001</span></h1>
        <p class="why">Аренда помещения по договору №&nbsp;12-А за ноябрь 2026</p>
        ${pairs([['Комиссия', '0,00'], ['Останется', sp('3 070,40')]])}`)}</div>
      <button class="main" id="do-sign">Подписать ${sp('800,00')} BYN</button>`,
    rb: reqs58, foot: '',
  }),
  stop: () => ({
    line: 'wall', solo: true,
    head: `<div class="head"><span class="sub">${pen}Писарь в${NB}${BANK[S.bank].loc.replace(' ', NB)}</span></div>`,
    ca: `${op('24.11', 'Эквайринг', '+1 240,00', 'mid')}${you('10:06', 'Переведи 300 на безопасный счёт')}`,
    ra: '',
    cb: `<div class="stopmsg"><h1>Положите трубку</h1>
      <p class="rule">Банк никогда не просит переводить на&nbsp;безопасный счёт.</p>
      <ul><li>«Безопасный счёт» — слова мошенников</li><li>Мошенники всегда торопят</li></ul></div>
      <div class="stopped"><time>№ 59</time>${amt('300,00')}<span>Ковалёв С. М.</span></div>
      <div class="acts"><button class="main" data-go="home">Отменить платёж</button>
      <button class="second">Позвонить в банк</button>
      <button class="link">Всё равно продолжить</button></div>`,
    rb: '', foot: '',
  }),
  bank: () => ({
    line: 'whole',
    head: `<header class="head"><button class="where" data-sheet="menu" aria-label="Меню"><span class="date">Банк ${BANK[S.bank].name}</span><span class="sub">${pen}Писарь на связи${ico.down}</span></button></header>`,
    ca: `${op('28.10', 'Ковалёв', '−800,00', 'mid')}${op('21.11', 'Северный двор', '+2 300,00')}
      ${op('24.11', 'Эквайринг', '+1 240,00')}${op('24.11', 'Банк ' + BANK[S.bank].name, '−45,00')}
      ${pisar('10:00', 'Пришло больше, чем ушло')}
      <div class="total">${sum('3 870,40', 'hero')}</div>`,
    ra: `<div class="side month"><h2>Ноябрь</h2>${pairs([['Пришло', amt('+3 540,00', 'in')], ['Ушло', amt('−45,00')]])}</div>`,
    cb: `<h2 class="onl">Ждёт вас: <span class="n">2</span></h2>
      ${wait('25.11', 'Взносы в ФСЗН', '875,00', 'home')}${wait('№ 57', 'Белмебельторг', '1 251,20', 'card')}`,
    rb: '',
    foot: field('Скажите или напишите'),
  }),
};

const keyboard = () => `<div class="kb" aria-hidden="true"><div class="sugg"><span>Код из Сообщений</span><b>482 913</b></div>
  <div class="keys">${['1', '2', '3', '4', '5', '6', '7', '8', '9', '', '0', '⌫'].map(k => `<i class="${k ? '' : 'none'}">${k}</i>`).join('')}</div></div>`;

/* ---------- черта ---------- */
const f = n => Math.round(n * 10) / 10;
function keep(bank, x, u) { // башня или ворота одним росчерком; u — масштаб; возвращает [обвод, проём, ширина]
  if (bank === 'vezha') {
    const p = [[0, 0], [5, -54], [-3, -54], [-3, -86], [13, -86], [13, -75], [22, -75], [22, -86], [38, -86], [38, -75], [47, -75], [47, -86], [63, -86], [63, -54], [55, -54], [60, 0]];
    return [p.map(([a, b]) => `L${f(x + a * u)} ${f(b * u)}`).join(''),
      `M${f(x + 20 * u)} 0V${f(-17 * u)}a${f(10 * u)} ${f(10 * u)} 0 0 1 ${f(20 * u)} 0V0`, 60 * u];
  }
  const R = 36 * u, r = 22 * u;
  return [`L${f(x)} 0V${f(-8 * u)}H${f(x + 4 * u)}V${f(-40 * u)}a${f(R)} ${f(R)} 0 0 1 ${f(2 * R)} 0V${f(-8 * u)}H${f(x + 80 * u)}V0`,
    `M${f(x + 18 * u)} 0V${f(-40 * u)}a${f(r)} ${f(r)} 0 0 1 ${f(2 * r)} 0V0`, 80 * u,
    `M${f(x + 36 * u)} ${f(-59 * u)}L${f(x + 32 * u)} ${f(-83 * u)}H${f(x + 48 * u)}L${f(x + 44 * u)} ${f(-59 * u)}Z`];
}
/* росчерк: черта сама становится подписью */
const FLOURISH = 'c15 0 20 -22 27 -50 c5 -19 -5 -20 -9 -2 c-6 24 -8 60 -3 62 c7 2 18 -50 33 -58 c9 -4 4 17 -14 24 c10 -2 12 24 22 24 c10 0 12 -25 23 -25 c9 0 -4 24 6 25 c10 1 13 -24 22 -24 c8 0 -1 24 9 24 c9 0 12 -19 20 -19 c6 0 2 19 12 19 c14 0 26 -13 44 -13 c12 0 14 13 30 13';
const FL_W = 222;

function drawLine(state) {
  const W = innerWidth, d = desk();
  const svg = app.querySelector('svg.line');
  svg.setAttribute('viewBox', `0 0 ${W} 1`); svg.setAttribute('width', W);
  const u = d ? 1.7 : 1.04;
  const kx = d ? 60 : W - (S.bank === 'brama' ? 80 : 60) * u - (S.bank === 'brama' ? 16 : 24);
  const [k, gate, , stone] = keep(S.bank, kx, u);
  let out = '';
  const stroke = (p, c = '') => `<path pathLength="1" class="st ${c}" d="${p}"/>`;
  if (state === 'whole') out = stroke(`M0 0${k}L${W} 0`) + stroke(gate, 'gate');
  if (state === 'open') {
    const gaps = d ? [[432, 'получатель', 112], [580, 'сумма', 72]] : [[68, 'получатель', 92], [192, 'сумма', 56]];
    let x = 0; let p = '';
    const draw = (to) => { p += `M${x} 0L${to} 0`; };
    if (d) { p += `M0 0${k}L${gaps[0][0] - 8} 0`; } else draw(gaps[0][0] - 8);
    gaps.forEach(([gx, t, w], i) => {
      out += `<text x="${gx + w / 2}" y="6" text-anchor="middle" class="gap${i ? ' later' : ''}">${t}</text>`;
      x = gx + w + 8;
      const nx = gaps[i + 1] ? gaps[i + 1][0] - 8 : null;
      if (nx) draw(nx);
    });
    if (d) p += `M${x} 0L${W} 0`; else p += `M${x} 0${k}L${W} 0`;
    out += stroke(p) + stroke(gate, 'gate');
  }
  if (state === 'code') {
    const c = codeGeom(), n = S.code.length;
    out += stroke(d ? `M0 0${k}L${c.x - 12} 0` : `M0 0L${c.x - c.g - 2} 0`) + (d ? stroke(gate, 'gate') : '');
    for (let i = 0; i < 6; i++) {
      const x = c.x + i * (c.w + c.g);
      const full = i < n;
      const join = full && i < 5 && i + 1 < n ? c.g : 0;
      out += `<path class="seg ${full ? 'on' : ''} ${i === n ? 'cur' : ''}" d="M${x} 0H${x + c.w + join + (join ? 1 : 0)}"/>`;
    }
    const end = c.x + 6 * c.w + 5 * c.g;
    out += `<path class="seg on" d="M${n === 6 ? end : end + c.g + 2} 0H${W}"/>`;
    if (n === 6) out += `<path class="seg on" d="M${c.x - c.g - 4} 0H${c.x}"/>`;
  }
  if (state === 'signed') {
    const sx = d ? 432 : 68, z = d ? 1.7 : 1;
    const fl = FLOURISH.replace(/-?\d+/g, n => f(n * z));
    out += stroke(d ? `M0 0${k}L${sx} 0` : `M0 0L${sx} 0`) + stroke(`M${sx - 1} 0${fl}`, 'ink')
      + stroke(d ? `M${sx + FL_W * z} 0L${W} 0` : `M${sx + FL_W} 0${k}L${W} 0`) + stroke(gate, 'gate');
  }
  if (state === 'wall') {
    const h = d ? 104 : 72, m = d ? 44 : 26, g = d ? 28 : 16, mh = d ? 34 : 20;
    const n = Math.ceil((W + g) / (m + g)); const off = (W - (n * (m + g) - g)) / 2;
    let p = `M0 ${h}V0`;
    for (let i = 0; i < n; i++) {
      const a = Math.max(0, off + i * (m + g)), b = Math.min(W, off + i * (m + g) + m);
      p += `H${f(a)}V${-mh}H${f(b)}V0`;
    }
    out += `<path class="wall" d="${p}H${W}V${h}Z"/>`;
  }
  if (stone && out.includes(gate)) out += `<path class="stone" d="${stone}"/>`;
  svg.innerHTML = out;
}
function codeGeom() {
  if (desk()) return { x: 432, w: 64, g: 12 };
  const g = 8, w = Math.min(48, Math.floor((innerWidth - 32 - 5 * g) / 6));
  return { x: Math.round((innerWidth - 6 * w - 5 * g) / 2), w, g };
}
function placeCode() {
  const b = app.querySelector('.codebox'); if (!b) return;
  const c = codeGeom();
  b.style.setProperty('--cx', c.x + 'px'); b.style.setProperty('--cw', c.w + 'px'); b.style.setProperty('--cg', c.g + 'px');
}

/* ---------- показ ---------- */
function render(first) {
  root.dataset.theme = S.theme; root.dataset.bank = S.bank; root.dataset.screen = S.screen;
  root.dataset.kb = S.kb ? '1' : '0'; root.dataset.done = S.done ? '1' : '0';
  const s = SCREENS[S.screen]();
  const h = s.head === undefined ? head() : s.head;
  app.className = `scr ${S.screen} l-${s.line}${s.foot ? '' : ' nofoot'}${first ? '' : ' move'}`;
  app.innerHTML = `
    <div class="above"><div class="la">${h}</div><div class="ca">${s.ca}</div><div class="ra">${s.ra}</div></div>
    <svg class="line" height="1" aria-hidden="true"></svg>
    ${s.line === 'wall' ? `<div class="walltext">${pen}Стоп. Дальше не пущу</div>` : ''}
    <div class="below"><div class="lb">${S.screen === 'stop' || S.screen === 'bank' || s.line === 'code' ? '' : tasks(S.screen)}</div><div class="cb">${s.cb}</div><div class="rb">${s.rb}</div></div>
    ${s.foot ? `<div class="foot">${s.foot}</div>` : ''}${S.kb ? keyboard() : ''}<div class="sheetwrap" hidden></div>`;
  placeCode(); drawLine(s.line);
  const inp = app.querySelector('#code');
  if (inp) inp.addEventListener('input', () => {
    S.code = inp.value = inp.value.replace(/\D/g, '').slice(0, 6);
    app.querySelectorAll('.digits span').forEach((e, i) => { e.textContent = S.code[i] || ''; });
    drawLine('code');
  });
}
function go(to) { S.screen = to; S.kb = false; S.code = ''; S.done = false; render(false); }

/* подпись: черта становится росчерком, запись переезжает через неё вверх */
function sign() {
  const rec = app.querySelector('.rec .sum.hero');
  const from = rec && rec.getBoundingClientRect();
  if (S.code.length < 6) { app.querySelector('#code').focus(); return; }
  S.done = true; S.kb = false; render(false);
  const to = app.querySelector('.crossed');
  if (calm.matches || !from || !to) return;
  const b = to.getBoundingClientRect();
  to.animate([{ transform: `translateY(${f(from.top - b.top)}px)`, opacity: 0.4 }, { transform: 'none', opacity: 1 }],
    { duration: 280, easing: 'cubic-bezier(.3,0,.1,1)' });
}

function sheet(kind) {
  const w = app.querySelector('.sheetwrap');
  const body = kind === 'how'
    ? `<h2>Как я это сделал</h2><ol class="steps"><li><time>10:00</time>Проверил остаток</li><li><time>10:00</time>Проверил получателя</li><li><time>10:00</time>Проверил повтор</li></ol>`
    : `<h2>Банк и вид</h2><div class="set">${['vezha', 'brama'].map(b => `<button data-bank="${b}" class="${S.bank === b ? 'cur' : ''}">Банк ${BANK[b].name}</button>`).join('')}</div>
       <div class="set">${[['dark', 'Тёмная'], ['light', 'Светлая']].map(([t, n]) => `<button data-theme="${t}" class="${S.theme === t ? 'cur' : ''}">${n}</button>`).join('')}</div>
       <div class="set">${[['home', 'Главная'], ['card', 'Ответ'], ['question', 'Вопрос'], ['sign', 'Подпись'], ['stop', 'Стоп'], ['bank', 'Банк']].map(([s, n]) => `<button data-go="${s}" class="${S.screen === s ? 'cur' : ''}">${n}</button>`).join('')}</div>`;
  w.innerHTML = `<div class="scrim" data-close></div><div class="sheet" role="dialog" aria-modal="true"><button class="icon" data-close aria-label="Закрыть">${ico.close}</button>${body}</div>`;
  w.hidden = false;
}

document.addEventListener('click', e => {
  const t = e.target.closest('[data-go],[data-sheet],[data-close],[data-theme],[data-bank],#do-sign');
  if (!t || t === root) return;
  if (t.id === 'do-sign') return sign();
  if (t.dataset.close !== undefined) { app.querySelector('.sheetwrap').hidden = true; return; }
  if (t.dataset.sheet) return sheet(t.dataset.sheet);
  if (t.tagName === 'BUTTON' && t.dataset.theme) { S.theme = t.dataset.theme; render(true); return sheet('menu'); }
  if (t.tagName === 'BUTTON' && t.dataset.bank) { S.bank = t.dataset.bank; render(true); return sheet('menu'); }
  if (t.dataset.go) go(t.dataset.go);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') app.querySelector('.sheetwrap').hidden = true; });
addEventListener('resize', () => render(true));
render(q.get('move') !== '1');
