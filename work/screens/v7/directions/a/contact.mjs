// Лист-сборка: node contact.mjs <имя.png> <ширина> <снимок> <снимок>…  (только чтобы посмотреть глазами)
import { createRequire } from "node:module"; import path from "node:path"; import fs from "node:fs"; import { fileURLToPath } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url)); const require = createRequire(path.join(here, "../../../../../apps/web/package.json"));
const { chromium } = require("playwright-core"); const [name, w, ...list] = process.argv.slice(2);
const b = await chromium.launch({ channel: "msedge" }); const p = await b.newPage({ viewport: { width: list.length * (+w + 16) + 16, height: 100 } });
await p.setContent(`<body style="margin:0;background:#777;display:flex;gap:16px;padding:16px">${list.map((f) => `<img style="width:${w}px;display:block;align-self:start" src="data:image/png;base64,${fs.readFileSync(path.join(here, "shots", f + ".png")).toString("base64")}">`).join("")}</body>`);
await p.screenshot({ path: path.join(here, "shots", name + ".png"), fullPage: true }); await b.close();
