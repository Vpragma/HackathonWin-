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
import "./styles/variant-b.css";
import "./styles/v2.css";
import "./styles/v4.css";
import "./styles/v5.css";
import { App } from "./App";
import { createApi } from "./api";
import { bankName } from "./bankChoice";
import { startTypography } from "./format/typo";

document.title = bankName();
// Вариант Б экрана подписи — только для сравнения на защите (work/DESIGN.md, 9.2): ?variant=b.
if (new URLSearchParams(window.location.search).get("variant") === "b") document.documentElement.dataset.variant = "b";

const root = document.getElementById("root");
if (!root) throw new Error("Нет #root в index.html");

createRoot(root).render(
  <StrictMode>
    <App api={createApi()} />
  </StrictMode>,
);
// Типографика показа: без висячих предлогов и разрывов «66,2 / %» (круг 6 проверки вида) — по узлам текста
startTypography(root);
