import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Токены и общие правила — от дизайнера (apps/web/src/design/), раскладка экранов — наша.
import "./design/tokens.css";
import "./design/base.css";
// Направление дизайна (?theme=chernila|sverka|marshrut|neutral) — модуль дизайнера.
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
import { App } from "./App";
import { createApi } from "./api";
import { bankName } from "./bankChoice";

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
