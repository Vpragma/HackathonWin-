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
})();
