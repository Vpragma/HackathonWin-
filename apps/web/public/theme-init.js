// Тема оформления до первой отрисовки (docs/12-design-v2.md, раздел 2): без мигания при загрузке.
// Обычный скрипт с того же адреса — Content-Security-Policy «script-src 'self'» его пускает, встроенный — нет.
// Порядок: ?theme=… в адресе (для снимков, не запоминается) → выбор человека → тёмная.
(function () {
  var root = document.documentElement;
  var theme = "dark";
  try {
    var asked = new URLSearchParams(window.location.search).get("theme");
    var saved = window.localStorage.getItem("veza.theme");
    if (asked === "dark" || asked === "light") theme = asked;
    else if (saved === "dark" || saved === "light") theme = saved;
  } catch (e) {
    theme = "dark";
  }
  root.setAttribute("data-theme", theme);
  // Цветовая система: ?palette=v|a|b|c → выбор человека → «v» (docs/17-design-v4.md); акцент — ?accent=…
  var palette = "v";
  var known = { v: 1, a: 1, b: 1, c: 1 };
  try {
    var askedPalette = new URLSearchParams(window.location.search).get("palette");
    var savedPalette = window.localStorage.getItem("veza.palette");
    if (known[askedPalette]) palette = askedPalette;
    else if (known[savedPalette]) palette = savedPalette;
    var accent = new URLSearchParams(window.location.search).get("accent") || window.sessionStorage.getItem("veza.accent");
    if (accent === "amber" || accent === "orange" || accent === "blue" || accent === "cyan") {
      root.setAttribute("data-accent", accent);
      window.sessionStorage.setItem("veza.accent", accent);
    }
  } catch (e) {
    palette = "v";
  }
  root.setAttribute("data-palette", palette);
})();
