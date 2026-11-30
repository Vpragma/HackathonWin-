/* Знаки. Перо, башня и ворота — контуры из apps/web/src/assets/{art,banks}; росчерк, печать, водяной знак нарисованы здесь. */
(function () {
  const TOWER = "M42 54h44l6 58H74V92a10 10 0 0 0-20 0v20H36zM30 22h16v10h10V22h16v10h10V22h16v26a6 6 0 0 1-6 6H36a6 6 0 0 1-6-6zM60 66a4 4 0 0 1 8 0v8a4 4 0 0 1-8 0z";
  const GATE = "M6.8 14.6a9.2 9.2 0 0 1 18.4 0h-4.3a4.9 4.9 0 0 0-9.8 0zM7.2 15.9h3.8v8.3H7.200zM21 15.900h3.800v8.300H21zM6 25.200h6.200v1.700H6zM19.800 25.200H26v1.700h-6.200z";
  const bank = () => document.documentElement.dataset.bank === "brama"
    ? { name: "Банк Брама", in: "Банке Брама", d: GATE, box: [4, 3, 24, 25.5] }
    : { name: "Банк Вежа", in: "Банке Вежа", d: TOWER, box: [26, 18, 76, 98] };

  /* Перо Писаря: знак из набора, со щелью и отверстием. */
  const pen = (cls) => `<svg class="${cls || "pen"}" viewBox="25 25 62 74" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M88 30c-22 4-40 20-48 44l-6 22 22-6c24-8 40-26 44-48z" transform="translate(-6 0)"/><path d="M34 90l27-27" stroke="var(--under)" stroke-width="5" stroke-linecap="round"/><circle cx="64" cy="60" r="5.500" fill="var(--under)"/></svg>`;

  const bankMark = (cls) => { const b = bank(); return `<svg class="${cls}" viewBox="${b.box.join(" ")}" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="${b.d}"/></svg>`; };

  /* Водяной знак: линейная гравюра. Тонкие волны по всему полю, внутри силуэта банка волны толще. */
  function engraving(w, h, opts) {
    const b = bank(), o = Object.assign({ x: w - 190, y: -14, size: 190, step: 3.6 }, opts || {});
    o.x = Math.min(o.x, w - 0.86 * o.size * b.box[2] / b.box[3]);
    const line = (y) => {
      let d = `M-10 ${y.toFixed(1)}`;
      for (let x = 0; x <= w + 40; x += 20) d += ` Q${x - 5} ${(y + 4 * Math.sin((x + y * 2.1) / 46)).toFixed(1)} ${x} ${(y + 4 * Math.sin((x + 20 + y * 2.1) / 46)).toFixed(1)}`;
      return d;
    };
    let d = "";
    for (let y = -6; y < h + 10; y += o.step) d += line(y);
    const k = o.size / b.box[3], id = "eg" + Math.round(Math.random() * 1e9);
    return `<svg class="engr" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMaxYMid slice" aria-hidden="true"><defs><clipPath id="${id}"><path clip-rule="evenodd" d="${b.d}" transform="translate(${o.x - b.box[0] * k} ${o.y - b.box[1] * k}) scale(${k})"/></clipPath></defs><path class="thin" d="${d}"/><g clip-path="url(#${id})"><path class="thick" d="${d}"/></g></svg>`;
  }

  /* Роспись: «Кравченко» одной линией с росчерком. Вымышленная. */
  const sign = () => `<svg class="sign" viewBox="0 0 220 90" aria-hidden="true">
    <path pathLength="1" d="M22 18C20 40 15 60 8 76M50 20C42 32 30 43 17 48c13 1 20 13 27 24 6-2 9-12 12-20 1 8-3 17 1 19 5 1 9-12 14-18 6-5 10-2 8 3-3 8-13 18-13 12 1-7 13-14 16-13-2 5-4 12 0 14 5 1 10-14 14-15 5 1-1 11 1 14 4 1 8-9 12-15-1 5-3 13 1 14 6 0 10-16 16-14 3 2-5 8-5 8s9 1 6 5c-4 5-12 2-9-2"/>
    <path pathLength="1" d="M128 64c14-14 22-12 19-5-2 7-12 10-9 3 5-9 19-8 25-6 10 3 22-4 46-24C190 52 150 80 84 80c-30 0-50-4-46-8 8-7 70-2 170-14"/></svg>`;

  /* Печать банка: два кольца, текст по кругу, знак банка и дата. */
  function stamp() {
    const b = bank(), k = 46 / b.box[3], id = "st" + Math.round(Math.random() * 1e9);
    return `<svg class="stamp" viewBox="0 0 160 160" aria-hidden="true"><defs>
      <path id="${id}" d="M80 80m-57 0a57 57 0 1 1 114 0a57 57 0 1 1-114 0"/>
      <filter id="${id}r" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency=".9" numOctaves="2" seed="4" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="2.4" result="e"/><feColorMatrix in="n" values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 -5 3.600" result="m"/><feComposite in="e" in2="m" operator="in"/></filter></defs>
      <g filter="url(#${id}r)" fill="none" stroke="currentColor"><circle cx="80" cy="80" r="75" stroke-width="3.500"/><circle cx="80" cy="80" r="49" stroke-width="1.600"/>
      <text fill="currentColor" stroke="none"><textPath href="#${id}" textLength="350" startOffset="0">ПРИНЯТО · ${b.name.toUpperCase()} · 25.11.2026 ·</textPath></text>
      <g transform="translate(${80 - (b.box[0] + b.box[2] / 2) * k} ${80 - (b.box[1] + b.box[3] / 2) * k}) scale(${k})"><path d="${b.d}" fill="currentColor" stroke="none" fill-rule="evenodd"/></g></g></svg>`;
  }

  /* Штамп «ОСТАНОВЛЕНО»: рамка и буквы с неровной краской. */
  const stopStamp = () => `<svg class="stopstamp" viewBox="0 0 330 92" role="img" aria-label="Остановлено"><defs><filter id="ss" x="-4%" y="-8%" width="108%" height="116%"><feTurbulence type="fractalNoise" baseFrequency=".55" numOctaves="3" seed="11" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="3" result="e"/><feColorMatrix in="n" values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 -7 4.700" result="m"/><feComposite in="e" in2="m" operator="in"/></filter></defs>
    <g filter="url(#ss)" fill="none" stroke="currentColor"><rect x="5" y="5" width="320" height="82" rx="4" stroke-width="6"/><text x="165" y="62" text-anchor="middle" textLength="286" lengthAdjust="spacingAndGlyphs" fill="currentColor" stroke="none">ОСТАНОВЛЕНО</text></g></svg>`;

  const ICON = {
    mic: '<path d="M12 15a3.500 3.500 0 0 0 3.500-3.500v-5a3.500 3.500 0 0 0-7 0v5A3.500 3.500 0 0 0 12 15zM5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3"/>',
    clip: '<path d="M19 11.500l-7.300 7.300a4.600 4.600 0 0 1-6.500-6.500l7.700-7.700a3 3 0 0 1 4.300 4.300l-7.600 7.600a1.500 1.500 0 0 1-2.200-2.100l6.800-6.900"/>',
    down: '<path d="M7 10l5 5 5-5"/>', back: '<path d="M14.500 6l-6 6 6 6"/>', close: '<path d="M6.500 6.500l11 11M17.500 6.500l-11 11"/>',
    send: '<path d="M12 19V5.500M6 11l6-6 6 6"/>',
  };
  const icon = (n) => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${ICON[n]}</svg>`;
  window.M = { bank, pen, bankMark, engraving, sign, stamp, stopStamp, icon };
})();
