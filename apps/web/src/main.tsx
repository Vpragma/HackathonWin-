import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Токены и общие правила (apps/web/src/design/): цвета двух тем — themes.css, остальное — tokens.css.
import "./design/tokens.css";
import "./design/base.css";
// Тема оформления: тёмная или светлая, выбор человека запоминается (docs/12-design-v2.md, раздел 2).
import "./design/theme";
import "./styles/ui.css";
import "./styles/shell.css";
import "./styles/home.css";
import "./styles/chat.css";
import "./styles/sign.css";
import "./styles/stage2.css";
import "./styles/money.css";
import "./styles/service.css";
import "./styles/caps.css";
import "./styles/v2.css";
import "./styles/v4.css";
import "./styles/v5.css";
import "./styles/v6.css";
import "./styles/v6-pages.css";
import "./styles/v6-second.css";
import "./styles/phone.css";
import "./styles/phone-second.css";
// Вид v7 «Лист»: последним — сильнее прошлых кругов (src/v7/README.md)
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource-variable/literata/opsz-italic.css";
import "./v7/tokens.css";
import "./v7/paper.css";
import "./v7/shell.css";
import "./v7/bank.css";
import "./v7/home.css";
import { App } from "./App";
import { createApi } from "./api";
import { bankName } from "./bankChoice";
import { startTypography } from "./format/typo";
import { applyBankLook } from "./v7/bank";

document.title = bankName();
applyBankLook();
const root = document.getElementById("root");
if (!root) throw new Error("Нет #root в index.html");

createRoot(root).render(
  <StrictMode>
    <App api={createApi()} />
  </StrictMode>,
);
// Типографика показа: без висячих предлогов и разрывов «66,2 / %» (круг 6 проверки вида) — по узлам текста
startTypography(root);
