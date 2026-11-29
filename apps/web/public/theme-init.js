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
  // Цветовая система (docs/16-design-v3.md): ?palette=a|b|c → выбор человека → «Вишня»
  var palette = "c";
  try {
    var askedPalette = new URLSearchParams(window.location.search).get("palette");
    var savedPalette = window.localStorage.getItem("veza.palette");
    if (askedPalette === "a" || askedPalette === "b" || askedPalette === "c") palette = askedPalette;
    else if (savedPalette === "a" || savedPalette === "b" || savedPalette === "c") palette = savedPalette;
  } catch (e) {
    palette = "c";
  }
  root.setAttribute("data-palette", palette);
})();
