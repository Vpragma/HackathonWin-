// Проверки одного экрана; их зовут shoot.mjs (снимки) и board.html (живьём).
window.CHECK = () => {
  const bad = [], W = innerWidth, H = innerHeight;
  const vis = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden'; };
  const name = e => (e.className?.baseVal ?? e.className ?? '') + ' «' + (e.textContent || '').trim().slice(0, 24) + '»';
  const inKb = e => e.closest('.kb');
  // 1. обрезано и за краем
  const tw = document.createTreeWalker(document.getElementById('app'), NodeFilter.SHOW_TEXT);
  const texts = [];
  while (tw.nextNode()) { const n = tw.currentNode; if (!n.textContent.trim()) continue; const e = n.parentElement; if (!vis(e) || inKb(e)) continue;
    const g = document.createRange(); g.selectNodeContents(n); const r = g.getBoundingClientRect(); if (r.width) texts.push([e, n.textContent.trim(), r]); }
  for (const [e, t, r] of texts) {
    if (r.left < -1 || r.right > W + 1 || r.top < -1 || r.bottom > H + 1) bad.push(`за краем: ${t.slice(0, 24)} ${Math.round(r.left)},${Math.round(r.top)}–${Math.round(r.right)},${Math.round(r.bottom)}`);
    for (let p = e; p && p.id !== 'app'; p = p.parentElement) { const c = getComputedStyle(p); if (c.overflow !== 'visible' && c.overflowX !== 'visible') { const b = p.getBoundingClientRect(); if (r.left < b.left - 1 || r.right > b.right + 1 || r.top < b.top - 2 || r.bottom > b.bottom + 2) bad.push(`обрезано: ${t.slice(0, 24)} в .${p.className}`); } }
  }
  if (document.documentElement.scrollWidth > W) bad.push('горизонтальная прокрутка');
  // 2. тексты не налезают друг на друга
  for (let i = 0; i < texts.length; i++) for (let j = i + 1; j < texts.length; j++) {
    const a = texts[i][2], b = texts[j][2];
    const x = Math.min(a.right, b.right) - Math.max(a.left, b.left), y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    const fa = parseFloat(getComputedStyle(texts[i][0]).fontSize), fb = parseFloat(getComputedStyle(texts[j][0]).fontSize);
    if (x > 2 && y > Math.max(fa, fb) * 0.5 && texts[i][0].parentElement !== texts[j][0].parentElement) bad.push(`наложение: ${texts[i][1].slice(0, 18)} × ${texts[j][1].slice(0, 18)}`);
  }
  // 3. касания
  const acts = [...document.querySelectorAll('button, a, input')].filter(e => vis(e) && !inKb(e));
  for (const e of acts) { const r = e.getBoundingClientRect(); if (r.height < 44 || r.width < 44) bad.push(`касание ${Math.round(r.width)}×${Math.round(r.height)}: ${name(e)}`); }
  for (let i = 0; i < acts.length; i++) for (let j = i + 1; j < acts.length; j++) { const a = acts[i].getBoundingClientRect(), b = acts[j].getBoundingClientRect();
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) bad.push(`кнопки друг на друге: ${name(acts[i])} × ${name(acts[j])}`); }
  // 4. контраст
  const rgb = s => (s.match(/[\d.]+/g) || []).map(Number);
  const lum = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const stopRed = getComputedStyle(document.documentElement).getPropertyValue('--stop');
  const bgOf = e => { if (e.closest('.walltext')) return rgb('rgb(194,48,42)'); for (let p = e; p; p = p.parentElement) { const c = rgb(getComputedStyle(p).backgroundColor); if (c.length === 3 || c[3] > .9) return c; } return [0, 0, 0]; };
  let min = 99;
  for (const [e, t] of texts) { if (e.closest('.blank b, .blank i')) continue; const c = getComputedStyle(e); let o = 1; for (let p = e; p; p = p.parentElement) o *= +getComputedStyle(p).opacity;
    const bg = bgOf(e); const col = rgb(e.closest('svg') ? c.fill : c.color).slice(0, 3).map((v, i) => v * o + bg[i] * (1 - o));
    const k = ratio(col, bg), big = parseFloat(c.fontSize) >= 24; if (k < min) min = k; if (k < (big ? 3 : 4.5)) bad.push(`контраст ${k.toFixed(2)}: ${t.slice(0, 24)}`); }
  // 5. клавиатура и главная кнопка
  const main = acts.filter(e => e.classList.contains('main'));
  if (main.length > 1) bad.push('главных кнопок ' + main.length);
  const kb = document.querySelector('.kb');
  if (kb && main[0] && main[0].getBoundingClientRect().bottom > kb.getBoundingClientRect().top) bad.push('кнопка под клавиатурой');
  if (main[0] && W < 600 && !kb) { const r = main[0].getBoundingClientRect(); if (r.height < 52) bad.push('главная кнопка ниже 52'); if ((r.top + r.height / 2) / H < .55) bad.push('главная кнопка выше нижних 45 %: ' + Math.round((r.top + r.height / 2) / H * 100)); }
  // 6. красное
  if (document.documentElement.dataset.screen !== 'stop') for (const e of document.querySelectorAll('#app *')) { const c = getComputedStyle(e); for (const v of [c.color, c.backgroundColor, c.fill]) if (v === 'rgb(194, 48, 42)') bad.push('красное вне «стоп»: ' + name(e)); }
  // 7. числа: самый крупный кегль один; слова; нажатия; кегли
  const sizes = {}; for (const [e, t] of texts) { const s = parseFloat(getComputedStyle(e).fontSize); (sizes[s] ||= []).push(t); }
  const words = texts.map(x => x[1]).join(' ').split(/\s+/).filter(w => /[А-Яа-яA-Za-z]{2}/.test(w)).length;
  return { bad: [...new Set(bad)], words, acts: acts.length, min: +min.toFixed(2), sizes: Object.keys(sizes).map(Number).sort((a, b) => b - a) };
};
