// Хозяин сайта на время прогона: поднимает `python -m apps.site` и гасит его, как только прогон Playwright кончился —
// сам, по ошибке или его закрыли. Нужен потому, что после каждого упавшего теста Playwright заводит нового исполнителя:
// сервер один на весь прогон, а не один на исполнителя.
import { execFileSync, spawn } from "node:child_process";

const [runner, python, cwd] = process.argv.slice(2);
const site = spawn(python, ["-m", "apps.site"], { cwd, stdio: ["ignore", "inherit", "inherit"] });

function stop() {
  try {
    if (process.platform === "win32") execFileSync("taskkill", ["/PID", String(site.pid), "/T", "/F"], { stdio: "ignore" });
    else site.kill("SIGKILL");
  } catch {
    /* уже погас */
  }
  process.exit(0);
}

site.on("exit", (code) => process.exit(code ?? 1));
setInterval(() => {
  try {
    process.kill(Number(runner), 0);
  } catch {
    stop();
  }
}, 1000);
