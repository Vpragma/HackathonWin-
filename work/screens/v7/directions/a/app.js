/* Направление А «Лист». Данные — дословно из единого набора (work/design-v7/research.md, раздел 5). */
(function () {
  const { bank, pen, bankMark, engraving, sign, stamp, stopStamp, icon } = window.M;
  const root = document.documentElement, app = document.getElementById("app");
  const state = { screen: root.dataset.screen, code: "", signed: false, payee: null, caution: false };
  const DESK = () => matchMedia("(min-width: 900px)").matches;
  const N = " ", B = " ";
  const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /* Сумма: рубли крупно, копейки и валюта мельче. В строках — одной величиной, столбцом. */
  const big = (r, k) => `<span class="big l${r.replace(/ /g, "").length}" aria-label="${r},${k} BYN"><span class="r">${r.replace(/ /g, N)}</span><span class="k">,${k}</span><span class="c">BYN</span></span>`;
  const flag = (t) => `<span class="flag" aria-hidden="true">${t || "Вы"}</span>`;
  const cell = (label, value, cls) => `<div class="cell ${cls || ""}"><span class="lab">${label}</span>${value}</div>`;

  /* Галочка карандашом: Писарь проверил эту клетку. На компьютере рядом на полях — что именно. */
  const tick = (t) => `<svg class="tick" data-note="${t}" viewBox="0 0 24 20" role="img" aria-label="${t}"><path d="M3 11c2 1.500 3.500 3.500 4.500 6.500C11 10 15 5 21.500 2"/></svg>`;
  const payer = () => `<div class="cell only-desk"><span class="lab">Плательщик</span><b class="name">ИП Кравченко О. Н.</b><span class="sub">${bank().name}</span></div>`;

  const top = () => `<header class="top">
    <button class="who" data-go="menu" aria-label="Писарь, ${bank().name}">${pen()}<span><b>Писарь</b><small>ИИ-помощник в ${bank().in}</small></span>${icon("down")}</button>
    <button class="me" data-menu aria-label="Меню: бумаги, банк, тема">КО</button></header>`;
  const topSign = (t) => `<header class="top"><button class="who back" data-go="card" aria-label="Назад к листу">${icon("back")}<span><b>${t}</b><small>${bank().name}</small></span></button></header>`;

  const say = (text, you) => `<section class="say">${you ? `<p class="you"><span>— </span>${esc(you)}</p>` : ""}<p class="pisar">${text}</p></section>`;

  const dock = (ph) => `<form class="dock" data-form><button type="button" class="ib" aria-label="Приложить счёт">${icon("clip")}</button>
    <label><span class="dash" aria-hidden="true">—</span><input type="text" placeholder="${ph}" aria-label="${ph}" autocomplete="off"></label>
    <button type="button" class="ib" aria-label="Сказать голосом">${icon("mic")}</button></form>`;

  const head = (title, no, date) => `<div class="head"><span>${title}${no ? ` <b>№${B}${no}</b>` : ""}</span><span class="date">${date || "25.11.2026"}</span></div>`;
  const strip = (t, go) => `<button class="strip" data-go="${go}">${t}</button>`;

  /* Место подписи: слева курсивом Писарь, справа пустая линейка и закладка «Вы». */
  const place = (left, opts) => `<div class="place ${(opts && opts.cls) || ""}">
    <div class="by"><span class="lab">${left.lab}</span><span class="hand">${left.val}</span>${left.how ? `<button class="how" data-how>Как я это сделал</button>` : ""}</div>
    <div class="line"><span class="lab">Ваша подпись</span><span class="rule"></span>${opts && opts.flag ? flag() : ""}</div></div>`;

  /* Бумаги на столе: только компьютер. */
  function papers(sel) {
    const wait = (n, who, sum, id, me) => `<li class="${sel === id ? "on" : ""}"><span class="leaf ${me ? "mine" : ""}"></span><span class="pw"><b>${who}</b><small>${n}</small></span><span class="ps">${sum}</span></li>`;
    const all = {
      home: [wait("срок 25.11", "Взносы в ФСЗН", "875,00", "fszn"), wait("№ 57", "Белмебельторг", `1${N}251,20`, "57", true)],
      card: [wait("№ 58", "Ковалёв С. М.", "800,00", "58", true), wait("№ 57", "Белмебельторг", `1${N}251,20`, "57", true), wait("срок 25.11", "Взносы в ФСЗН", "875,00", "fszn")],
      question: [wait("заполняю", "Новый перевод", "", "new"), wait("№ 57", "Белмебельторг", `1${N}251,20`, "57", true), wait("срок 25.11", "Взносы в ФСЗН", "875,00", "fszn")],
      stop: [wait("№ 59", "Ковалёв С. М.", "300,00", "59"), wait("№ 57", "Белмебельторг", `1${N}251,20`, "57", true), wait("срок 25.11", "Взносы в ФСЗН", "875,00", "fszn")],
    };
    const list = all[sel === "fszn" ? "home" : sel === "58" ? "card" : sel === "new" ? "question" : sel === "59" ? "stop" : "home"];
    return `<aside class="papers"><h2>Бумаги</h2><ul>${list.join("")}</ul><div class="bal"><span>На счёте</span><b>3${N}870,40</b></div></aside>`;
  }

  const S = {
    home: () => top() + papers("fszn") + say("Сегодня последний день взносов в&nbsp;ФСЗН") +
      `<main class="stage"><div class="pile"><div class="sheet back"><button class="peek" data-go="sign"><span><b>Белмебельторг</b><small>№${B}57 ждёт подписи</small></span><em>1${N}251,20</em>${flag()}</button></div>
        <article class="sheet front">${head("Платёжное поручение")}
        <div class="amount">${engraving(366, 240, { x: 196, y: 22, size: 250 })}${big("875", "00")}</div>
        <div class="cells">${payer()}<div class="cell"><span class="lab only-desk">Назначение</span><b class="name">Взносы в ФСЗН</b></div></div>
        ${place({ lab: "Заполнит", val: "Писарь" })}${strip("Подготовить платёж", "card")}</article></div></main>` +
      `<p class="rest"><span>На счёте</span> <b>3${N}870,40</b></p>` + dock("Напишите, что нужно"),

    card: () => top() + papers("58") + say("Заполнил, подпись за&nbsp;вами", "Заплати Ковалёву 800 за аренду") +
      `<main class="stage"><div class="pile"><article class="sheet front">${head("Платёжное поручение", "58")}
        <div class="amount">${engraving(366, 160, { x: 224, y: 16, size: 180 })}${big("800", "00")}<p class="words">Восемьсот белорусских рублей 00${B}копеек</p></div>
        <div class="cells">${payer()}${cell("Получатель", `<b class="name">ИП Ковалёв С. М.</b><span class="sub">УНП${B}991000029 · счёт${B}••${B}0001</span>${tick("Получателя нашёл")}`)}
        ${cell("Назначение", `<span class="txt">Аренда помещения по договору №${B}12-А за ноябрь 2026</span>${tick("Повтора нет")}`)}
        <div class="two">${cell("Комиссия", `<span class="txt n">0,00</span>`)}${cell("Останется", `<span class="txt n">3${N}070,40</span>${tick("Остатка хватает")}`)}</div></div>
        ${place({ lab: "Подготовил", val: "Писарь", how: true }, { flag: true })}${strip("Подписать", "sign")}</article></div></main>` + dock("Что изменить?"),

    question: () => {
      const p = state.payee;
      return top() + papers("new") + say("Кому перевести?", "Переведи деньги") +
      `<main class="stage"><div class="pile"><article class="sheet front blank">${head("Платёжное поручение")}
        <div class="amount">${engraving(366, 160, { x: 224, y: 14, size: 190 })}<span class="lab">Сумма</span><span class="dots"><em>BYN</em></span></div>
        <div class="cells">${payer()}${cell("Назначение", `<span class="gap"></span>`)}
        <div class="cell ask"><span class="lab">Получатель</span><span class="slot">${p ? `<b class="name fill">${p}</b>` : `<i class="caret"></i>`}</span>${flag()}</div></div>
        <div class="opts"><button data-payee="ООО «Белмебельторг»"><b>ООО «Белмебельторг»</b><span>УНП 991000031</span></button>
        <button data-payee="ИП Ковалёв С. М."><b>ИП Ковалёв С. М.</b><span>УНП 991000029</span></button></div></article></div></main>` + dock("Или впишите другого");
    },

    sign: () => topSign("Подпись") + papers("58") +
      `<main class="stage"><div class="pile"><article class="sheet stub">${head("Платёжное поручение", "58")}
        <div class="amount">${engraving(366, 160, { x: 224, y: 10, size: 190 })}${big("800", "00")}</div>
        <div class="to"><b class="name">ИП Ковалёв С. М.</b><span class="sub">счёт ••${B}0001</span></div>
        <div class="cells more">${cell("Назначение", `<span class="txt">Аренда помещения по договору №${B}12-А за ноябрь 2026</span>`)}</div></article>
        <article class="sheet front codes"><label class="codebox"><span class="title">${state.signed ? "Подписано" : "Код из SMS"}</span><span class="till">${state.signed ? "" : "до 10:05"}</span>
          <span class="slots">${[0, 1, 2, 3, 4, 5].map((i) => `<i class="${state.code.length === i && !state.signed ? "cur" : ""}">${state.signed ? "" : state.code[i] || ""}</i>`).join("")}
          <input id="code" type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]*" aria-label="Код из SMS, шесть цифр" value="${state.code}" ${state.signed ? "disabled" : ""}>
          ${state.signed ? sign() : flag()}</span></label>
          ${state.signed ? stamp() : ""}
          ${state.signed ? strip("К бумагам", "home") : `<button class="strip" data-sign>Подписать 800,00${B}BYN</button>`}</article></div></main>` +
      (state.signed ? say("Отдал лист банку. Скажу, когда исполнит") : say("Код мне не нужен: подпись ваша")),

    stop: () => `<section class="alarm"><p class="pisar">Я остановил платёж №${B}59</p><h1>Положите трубку</h1><p class="lead">Банк никогда не просит переводить на «безопасный счёт»</p><ul class="why"><li>Такого счёта не бывает</li><li>Так говорят только мошенники</li></ul></section>` + papers("59") +
      `<main class="stage"><div class="pile"><article class="sheet front dead">${head("Платёжное поручение", "59")}
        <div class="amount">${engraving(366, 160, { x: 214, y: 8, size: 170 })}${big("300", "00")}</div>
        <div class="cells">${cell("Получатель", `<b class="name">Ковалёв С. М.</b>`)}</div><div class="marks"></div><svg class="cross" preserveAspectRatio="none" viewBox="0 0 100 100" aria-hidden="true"><path d="M0 100L100 0"/></svg></article>${stopStamp()}</div></main>` +
      `<section class="act"><button class="cancel" data-go="home">Отменить платёж</button><button class="call">Позвонить в банк</button><button class="anyway" data-caution>${state.caution ? "Точно продолжить? Деньги не вернуть" : "Всё равно продолжить"}</button></section>`,

    bank: () => {
      const row = (d, who, what, sum, plus) => `<tr><td class="d">${d}</td><td class="w"><b>${who}</b><small>${what}</small></td><td class="s ${plus ? "plus" : ""}">${sum}</td></tr>`;
      return top() + papers("home") + say("Пришло больше, чем ушло") +
      `<main class="stage"><div class="pile"><div class="sheet back"><button class="peek" data-go="sign"><span><b>Белмебельторг</b><small>№${B}57 ждёт подписи</small></span><em>1${N}251,20</em>${flag()}</button></div><article class="sheet front stmt">${head(`Выписка по счёту ••${B}0001`)}
        <div class="amount">${engraving(366, 170, { x: 224, y: 14, size: 200 })}${big("3 870", "40")}</div>
        <table>${row("24.11", "Банк Вежа".replace("Вежа", bank().name.split(" ")[1]), "комиссия", "−45,00")}${row("24.11", "Эквайринг", "приход", `+1${N}240,00`, 1)}${row("21.11", "Северный двор", "приход", `+2${N}300,00`, 1)}${row("28.10", "Ковалёв", "аренда", "−800,00")}</table></article></div></main>` + dock("Спросите о деньгах");
    },
  };

  function render(anim) {
    root.dataset.screen = state.screen;
    if (state.signed) root.dataset.signed = "1"; else delete root.dataset.signed;
    app.className = "desk" + (anim && !root.dataset.still ? " anim" : "");
    app.innerHTML = S[state.screen]();
    document.title = "Писарь — Лист";
    lead(); document.fonts.ready.then(lead);
  }
  function go(s) { if (s === "menu") return menu(); state.screen = s; if (s !== "sign") { state.code = ""; state.signed = false; } state.payee = null; state.caution = false; render(true); scrollTo(0, 0); }

  /* Компьютер, вопрос: линия от пустой клетки к вариантам. */
  const ANCHOR = { home: ".amount .big", card: ".line", question: ".ask", sign: ".slots", bank: ".amount .big" };
  function lead() {
    const say = document.querySelector(".say"), a = document.querySelector(ANCHOR[state.screen]);
    document.querySelectorAll(".lead-line,.mnote").forEach((n) => n.remove());
    if (!say) return; document.querySelector(".pisar").style.marginTop = "";
    if (!DESK() || !a) return;
    const p = document.querySelector(".pisar");
    const ar = a.getBoundingClientRect(), y = state.screen === "card" ? ar.top + 24 : ar.top + ar.height / 2;
    p.style.marginTop = Math.max(0, y - p.getBoundingClientRect().top - 21) + "px";
    const sheet = document.querySelector(".sheet.front").getBoundingClientRect(), pr = p.getBoundingClientRect();
    const from = sheet.right + 22, dash = (yy) => { const l = document.createElement("i"); l.className = "lead-line"; l.style.cssText = `left:${from}px;top:${yy}px;width:${Math.max(0, pr.left - from - 14)}px`; app.append(l); };
    dash(y);
    document.querySelectorAll(".tick").forEach((t) => {
      const q = t.getBoundingClientRect(), n = document.createElement("p"), yy = q.top + q.height / 2;
      n.className = "mnote"; n.textContent = t.dataset.note; n.style.cssText = `left:${pr.left}px;top:${yy}px`; app.append(n); dash(yy);
    });
  }

  function sheetUp(html, label) {
    const d = document.createElement("div");
    d.className = "up" + (root.dataset.still ? "" : " anim");
    d.innerHTML = `<div class="veil" data-close></div><section class="slip" role="dialog" aria-modal="true" aria-label="${label}"><header><h2>${label}</h2><button class="ib" data-close aria-label="Закрыть">${icon("close")}</button></header>${html}</section>`;
    document.body.append(d);
    d.querySelector(".slip .ib").focus({ preventScroll: true });
  }
  const closeUp = () => document.querySelector(".up")?.remove();
  function menu() {
    const th = root.dataset.theme === "dark" ? "Светлая тема" : "Тёмная тема";
    const ot = root.dataset.bank === "vezha" ? "Банк Брама" : "Банк Вежа";
    sheetUp(`<button class="mi" data-to="home">Бумаги</button><button class="mi" data-to="bank">Выписка</button><button class="mi" data-theme-flip>${th}</button><button class="mi" data-bank-flip>${ot}</button>`, "Меню");
  }
  function how() {
    sheetUp(`<ol class="steps"><li>Получателя нашёл</li><li>Остатка хватает</li><li>Повтора нет</li><li>Заполнил лист № 58</li></ol><p class="sub">Подписать сам не могу: подпись ставите только вы.</p><button class="mi">Журнал</button><button class="mi">Что я видел</button>`, "Как я это сделал");
  }

  document.addEventListener("click", (e) => {
    const t = e.target.closest("button, [data-close]"); if (!t) return;
    if (t.dataset.close !== undefined) return closeUp();
    if (t.dataset.to) { closeUp(); return go(t.dataset.to); }
    if (t.dataset.themeFlip !== undefined) { root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark"; return closeUp(); }
    if (t.dataset.bankFlip !== undefined) { root.dataset.bank = root.dataset.bank === "vezha" ? "brama" : "vezha"; closeUp(); return render(); }
    if (t.dataset.menu !== undefined) return menu();
    if (t.dataset.how !== undefined) return how();
    if (t.dataset.caution !== undefined) { if (state.caution) return go("sign"); state.caution = true; t.textContent = "Точно продолжить? Деньги не вернуть"; return; }
    if (t.dataset.payee) { state.payee = t.dataset.payee; render(); setTimeout(() => go("card"), root.dataset.still ? 0 : 700); return; }
    if (t.dataset.sign !== undefined) { state.signed = true; return render(true); }
    if (t.dataset.go) return go(t.dataset.go);
  });
  document.addEventListener("input", (e) => {
    if (e.target.id !== "code") return;
    state.code = e.target.value.replace(/\D/g, "").slice(0, 6); e.target.value = state.code;
    document.querySelectorAll(".slots i").forEach((n, i) => { n.textContent = state.code[i] || ""; n.className = state.code.length === i ? "cur" : ""; });
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeUp(); });
  document.addEventListener("submit", (e) => { e.preventDefault(); const v = e.target.querySelector("input").value.toLowerCase(); go(/безопасн/.test(v) ? "stop" : /выписк|счёт|деньги на/.test(v) ? "bank" : /переведи деньги/.test(v) ? "question" : "card"); });
  addEventListener("resize", () => { root.style.setProperty("--vh", innerHeight + "px"); lead(); });
  if (new URLSearchParams(location.search).get("code")) state.code = new URLSearchParams(location.search).get("code");
  if (new URLSearchParams(location.search).get("signed")) state.signed = true;
  render(true);
})();
