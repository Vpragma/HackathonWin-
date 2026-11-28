import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Токены и общие правила — от дизайнера (apps/web/src/design/), раскладка экранов — наша.
import "./design/tokens.css";
import "./design/base.css";
// Направление дизайна (?theme=chernila|sverka|marshrut|neutral) — модуль дизайнера.
import "./design/theme";
import "./styles/app.css";
import "./styles/chat.css";
import "./styles/stage2.css";
import { App } from "./App";
import { createApi } from "./api";
import { config } from "./config";

document.title = config.bankName;

const root = document.getElementById("root");
if (!root) throw new Error("Нет #root в index.html");

createRoot(root).render(
  <StrictMode>
    <App api={createApi()} />
  </StrictMode>,
);
