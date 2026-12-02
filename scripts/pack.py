"""Архив проекта для переноса на другой компьютер: сохранённое состояние и собранный интерфейс, без ключей и данных.

    py scripts/pack.py                     # → .cache/release/hackathonwin-<дата>.zip
    py scripts/pack.py --check             # то же и проверка: распаковка в чистую папку, секреты, тесты ядра
    py scripts/pack.py --no-build          # не пересобирать интерфейс, взять готовый apps/web/dist
    py scripts/pack.py --no-web            # без собранного интерфейса: его соберёт установка на том компьютере
    py scripts/pack.py --verify ФАЙЛ.zip   # только проверить готовый архив

Что внутри: файлы из git на последнем коммите (git archive HEAD), apps/web/dist и RUN.txt — как запустить. Чего нет и
быть не может: .env, .venv, node_modules, данные (data), журналы (logs, evals/reports), снимки (work/screens,
work/design-v*), .cache, .git. После сборки архив проверяется на ключи — найдено что-то похожее, архив удаляется и
печатается, где искать (само значение — никогда). Как запустить на другом компьютере — docs/18-tz-day.md, раздел 6.
Последняя строка — PACK=OK или PACK=FAIL.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check  # noqa: E402
import dev  # noqa: E402
import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
OUT_DIR = ROOT / ".cache" / "release"
TZ_DATA = "work/tz/data/"  # не «data/» запуска, а набор организаторов
NEVER = (".env", ".venv/", "node_modules/", "data/", "logs/", ".cache/", ".git/", "__pycache__/")
# Есть в git, но на другом компьютере не нужно: снимки экранов, отчёты и журналы прогонов, события доски.
HEAVY = ("work/design-v", "work/screens/", "work/live-pass/", "work/board/events", "work/board/BOARD.md",
         "evals/reports/")  # fmt: skip
NEVER_SUFFIXES = (".sqlite", ".sqlite3", ".db", ".log")
TEXT_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".json", ".md", ".txt", ".html", ".css", ".toml", ".yaml", ".yml",
                 ".bat", ".sample", ".map", ".svg", ".cfg", ".ini", ".jsonl", ".mjs", ".xsd"}  # fmt: skip
CODE_SUFFIXES = {".py", ".ts", ".tsx", ".mjs", ".js", ".bat", ".json", ".toml"}
# Ключ модели начинается с «sk-ant-»: ищем его во всех файлах подряд, и в двоичных тоже.
KEY_RX = re.compile(rb"sk-ant-[A-Za-z0-9_\-]{16,}")
# Строка настроек с вписанным значением: ключ, токен или пароль, который забыли в файле.
SETTING_RX = re.compile(
    r"^(?:set\s+|export\s+)?(?:AGENT_\w*KEY|HW_TELEGRAM_TOKEN|HW_PASSWORD_\w+|HW_BANK_SERVICE_KEY|HW_MCP_ACCESS_TOKEN)"
    r"=[^\s\"'<{]{8,}\s*$",
    re.MULTILINE,
)
MUST = (
    "start.bat", "README.md", "START.md", "RUN.txt", "requirements.txt", "pyproject.toml", "conftest.py", ".env.sample",
    "scripts/setup.py", "scripts/dev.py", "scripts/serve.py", "scripts/reset_demo.py", "scripts/hwcommon.py",
    "scripts/new_operation.py", "scripts/new_bank_adapter.py", "apps/agent/main.py", "apps/mockbank/main.py",
    "apps/mockbank_b/main.py", "apps/registry/main.py", "apps/common/settings.py", "apps/web/package.json",
    "apps/web/package-lock.json", "apps/web/index.html", "texts/agent.ru.json", "texts/ui.ru.json",
    "demo/replay", "demo/invoices", "evals/run.py", "docs/18-tz-day.md",
)  # fmt: skip
# Тесты ядра: контракты, операции, подпись, политики, обезличивание, договор с банком, обязательные проверки.
CORE_TESTS = (
    "apps/common/tests", "apps/agent/tools/tests", "apps/agent/confirm/tests", "apps/agent/policy/tests",
    "apps/agent/privacy/tests", "apps/agent/gateway/tests/test_contract.py", "apps/agent/llm/tests",
    "tests/test_mandatory_checks.py",
)  # fmt: skip
NEEDS_GIT = "tests/test_mandatory_checks.py::test_stack_reports_tracked_files"
# То же, что делает start.bat, но внутри одного процесса: без портов и сети. Выполняется из распакованной папки.
SMOKE = """
import os, sys
sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts")]
import httpx
from fastapi.testclient import TestClient
import apps.agent.main, apps.mockbank.main, apps.mockbank_b.main, apps.registry.main, serve
from apps.agent.app import create_app as assistant
from apps.agent.llm.stub import StubProvider
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as bank

assert os.path.samefile(apps.agent.main.__file__, "apps/agent/main.py"), "код взят не из этой папки"
for name, module in (("банк А", apps.mockbank.main), ("банк Б", apps.mockbank_b.main), ("реестры", apps.registry.main),
                     ("помощник", apps.agent.main)):
    with TestClient(module.app) as client:
        assert client.get("/health").status_code == 200, name
with TestClient(serve.create_app()) as client:
    assert client.get("/_serve/health").status_code == 200, "интерфейс"
    if os.path.isfile("apps/web/dist/index.html"):
        page = client.get("/")
        assert page.status_code == 200 and 'id="root"' in page.text, "страница"
clock = FixedClock("2026-11-25T10:00:00+03:00")
app = bank(load_settings(), clock, db_path=":memory:", service_key="k", processing_delay_ms=0)
settings = load_settings(AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://bank.test")
agent = assistant(settings, clock, provider=StubProvider(), bank_transport=httpx.ASGITransport(app=app))
with TestClient(app) as money, TestClient(agent) as chat:
    access = money.post("/v1/auth/demo-login", json={"profile": "main"}).json()["access_token"]
    ask = {"message": "Сколько у меня денег?"}
    said = chat.post("/v1/chat", json=ask, headers={"Authorization": f"Bearer {access}"}).json()
    assert said["kind"] == "answer" and "BYN" in said["summary"], said["kind"]
print("банки, реестры, помощник и интерфейс отвечают; вход и «Сколько у меня денег?» — ответ с остатком")
"""
RUN_TXT = """Как запустить на этом компьютере (Windows 10 или 11)

1. Поставьте Python 3.12 с python.org (отметьте «Add python.exe to PATH») и Node.js LTS с nodejs.org.
2. Откройте эту папку в Проводнике, в адресной строке наберите powershell и нажмите Enter.
3. Один раз выполните: py scripts\\setup.py — последняя строка должна быть SETUP=OK.
4. Ключ модели (по желанию): откройте файл .env Блокнотом и впишите его после AGENT_CLAUDE_API_KEY=
5. Запуск — двойной клик по start.bat. Нет ключа или сети — в PowerShell: .\\start.bat --replay

Подробно и что делать, если не вышло, — docs\\18-tz-day.md, раздел 6.
"""


def forbidden(name: str) -> bool:
    """Чего в архиве быть не может никогда."""
    parts = name.split("/")
    if parts[-1] == ".env" or (parts[-1].startswith(".env.") and parts[-1] != ".env.sample"):
        return True
    if parts[-1] == "settings.local.json" or parts[-1].lower().endswith(NEVER_SUFFIXES):
        return True
    if name.startswith(TZ_DATA):
        return False  # учебные данные организаторов: они в git по их разрешению, без них банк из ТЗ не запустится
    return any(name.startswith(p) or f"/{p}" in f"/{name}" for p in NEVER if p.endswith("/"))


def heavy(name: str) -> bool:
    """Снимки, отчёты и журналы: в git есть, в архив не идут."""
    return name.startswith(HEAVY)


def secrets_in(name: str, raw: bytes) -> list[str]:
    """Похожее на ключ, токен или пароль в одном файле. Значение не показывается никогда."""
    found = []
    if KEY_RX.search(raw):
        found.append(f"{name}: похоже на ключ модели (значение не показываю)")
    if Path(name).suffix.lower() in TEXT_SUFFIXES or Path(name).name in (".env.sample", ".gitattributes"):
        text = raw.decode("utf-8", errors="ignore")
        found += [f"{name}: похоже на {label} (значение не показываю)" for label, rx in check.SECRET_PATTERNS
                  if rx.search(text) and not (label == "ключ Anthropic" and found)]  # fmt: skip
        if SETTING_RX.search(text):
            found.append(f"{name}: вписано значение ключа, токена или пароля (не показываю)")
    return found


def leaks(archive: Path) -> list[str]:
    found = []
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if forbidden(info.filename):
                found.append(f"{info.filename}: такого файла в архиве быть не должно")
                continue
            if not info.is_dir():
                found += secrets_in(info.filename, zf.read(info))
    return found


# --- сборка -----------------------------------------------------------------------------------------------
def unsaved(git: str) -> list[str]:
    """Несохранённые правки: в архив они не попадут, об этом надо сказать."""
    res = hw.run_capture([git, "-c", "safe.directory=*", "status", "--porcelain"], timeout=120)
    return [line for line in res.output.splitlines() if line.strip()] if res.code == 0 else []


def build_archive(git: str, out: Path, web: bool) -> str | None:
    """Собрать архив. Возвращает, что не вышло, или None."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=hw.cache_dir("tmp"), ignore_cleanup_errors=True) as tmp:
        raw = Path(tmp) / "head.zip"
        res = hw.run_capture([git, "-c", "safe.directory=*", "archive", "--format=zip", "-o", str(raw), "HEAD"],
                             timeout=300)  # fmt: skip
        if res.code != 0:
            return f"git archive не сработал:\n{hw.tail(res.output, 10)}"
        with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                if not info.is_dir() and not heavy(info.filename):
                    dst.writestr(info, src.read(info), compress_type=zipfile.ZIP_DEFLATED)
            dst.writestr("RUN.txt", RUN_TXT.replace("\n", "\r\n").encode("utf-8-sig"))
            dist = ROOT / "apps" / "web" / "dist"
            for f in sorted(dist.rglob("*")) if web else []:
                if f.is_file():
                    dst.write(f, f.relative_to(ROOT).as_posix())
    return None


# --- проверка распаковкой ---------------------------------------------------------------------------------
def unpack(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            path = (target / info.filename).resolve()
            if not path.is_relative_to(target.resolve()):
                raise ValueError(f"путь выходит из папки: {info.filename}")
        zf.extractall(target)


def composition(root: Path, web: bool) -> list[str]:
    """Чего не хватает для запуска и что лишнее — по распакованной папке."""
    problems = [f"нет {rel}" for rel in MUST if not (root / rel).exists()]
    if web and not (root / "apps/web/dist/index.html").is_file():
        problems.append("нет собранного интерфейса apps/web/dist")
    bat = root / "start.bat"
    if bat.is_file() and (b"\r\n" not in bat.read_bytes() or not bat.read_bytes().isascii()):
        problems.append("start.bat: нужны переносы строк Windows и только латиница")
    home = re.compile(r"[A-Za-z]:[\\/]+HackathonWin", re.IGNORECASE)
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.is_dir():
            continue
        if forbidden(name) or heavy(name):
            problems.append(f"лишнее: {name}")
        elif path.suffix.lower() in CODE_SUFFIXES and "dist/" not in name and not name.startswith("scripts/tests/"):
            if home.search(path.read_text(encoding="utf-8", errors="ignore")):
                problems.append(f"{name}: вписан путь этого компьютера — на другом не заработает")
    return problems


def verify(archive: Path, web: bool, tests: bool = True, where: Path | None = None) -> bool:
    """Распаковать в чистую папку: состав, секреты, установка «всё ли есть», запуск, тесты ядра. Папка убирается."""
    ok = True

    def step(name: str, problems: list[str], note: str = "") -> None:
        nonlocal ok
        badge = "[FAIL]" if problems else "[ OK ]"
        print(f"{badge} {name}" + (f" — {note}" if note and not problems else ""), flush=True)
        for p in problems[:20]:
            print(f"       {p}")
        ok = ok and not problems

    where = where or hw.cache_dir("release")
    with tempfile.TemporaryDirectory(prefix="check-", dir=where, ignore_cleanup_errors=True) as raw:
        root = Path(raw)
        try:
            unpack(archive, root)
        except (ValueError, zipfile.BadZipFile, OSError) as exc:
            step("распаковка", [str(exc)])
            return False
        files = [p for p in root.rglob("*") if p.is_file()]
        step("распаковка в чистую папку", [], f"файлов: {len(files)}")
        step("состав", composition(root, web), "всё для запуска есть, лишнего нет")
        bad = [x for p in files for x in secrets_in(p.relative_to(root).as_posix(), p.read_bytes())]
        step("секреты", bad, "ключей, токенов и паролей нет (искал и начало ключа модели во всех файлах)")
        python, _ = hw.tools_python()
        env = hw.base_env({"PYTHONPATH": str(root), "AGENT_LLM_PROVIDER": "stub"})
        res = hw.run_capture([python, "scripts/setup.py", "--check"], cwd=root, env=env, timeout=120)
        last = res.output.strip().splitlines()[-1:] or [""]
        step("установка (только посмотреть)", [] if res.code == 0 else [hw.tail(res.output, 8)], last[0])
        env |= {"HW_TESTING": "1", "HW_DATA_DIR": "data/check", "PYTHONDONTWRITEBYTECODE": "1"}
        res = hw.run_capture([python, "-c", SMOKE], cwd=root, env=env, timeout=300)
        last = res.output.strip().splitlines()[-1:] or [""]
        step("запуск из этой папки", [] if res.code == 0 else [hw.tail(res.output, 12)], last[0])
        if tests:
            # в архиве нет .git — и не должно быть: «сервис сдан» проверяем по файлам, проверку самого git не берём
            args = [python, "-m", "pytest", "--no-header", *CORE_TESTS, "--deselect", NEEDS_GIT]
            res = hw.run_capture(args, cwd=root, env={**env, "HW_TEST_WIP": "1"}, timeout=1800)
            step("тесты ядра из распакованной папки", [] if res.code == 0 else [hw.tail(res.output, 30)],
                 (res.output.strip().splitlines()[-1:] or [""])[0])  # fmt: skip
    return ok


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Архив проекта для другого компьютера")
    parser.add_argument("--no-build", action="store_true", help="не пересобирать интерфейс")
    parser.add_argument("--no-web", action="store_true", help="без собранного интерфейса")
    parser.add_argument("--out", type=Path, default=None, help="куда положить архив")
    parser.add_argument("--check", action="store_true", help="распаковать и проверить: состав, секреты, тесты ядра")
    parser.add_argument("--verify", type=Path, default=None, help="только проверить готовый архив")
    args = parser.parse_args(argv)

    def finish(ok: bool) -> int:
        print("PACK=OK" if ok else "PACK=FAIL")
        return 0 if ok else 1

    if args.verify is not None:
        if not args.verify.is_file():
            print(f"Нет файла {args.verify}")
            return finish(False)
        return finish(verify(args.verify, web=not args.no_web))

    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        print("Нужен git и репозиторий проекта: архив собирается из последнего коммита.")
        return finish(False)
    web = not args.no_web
    if web and not args.no_build:
        ok, note = dev.ensure_build(hw.base_env())
        print(f"Интерфейс: {note}")
        if not ok:
            return finish(False)
    if web and not (ROOT / "apps" / "web" / "dist" / "index.html").is_file():
        print("Нет собранного интерфейса apps/web/dist — запустите без --no-build или с --no-web.")
        return finish(False)
    edits = unsaved(git)
    if edits:
        print(f"Внимание: несохранённых правок — {len(edits)}, в архив они не попадут (архив — с последнего коммита).")
    stamp = datetime.now(timezone(timedelta(hours=3))).strftime("%Y%m%d-%H%M")
    out = args.out or OUT_DIR / f"hackathonwin-{stamp}.zip"
    trouble = build_archive(git, out, web)
    if trouble:
        print(trouble)
        return finish(False)
    problems = leaks(out)
    if problems:
        out.unlink()
        print("В архив попало лишнее — архив удалён:")
        for p in problems[:20]:
            print(f"  {p}")
        return finish(False)
    with zipfile.ZipFile(out) as zf:
        count = len(zf.namelist())
    print(f"Архив: {hw.rel(out)} ({out.stat().st_size / 1_000_000:.1f} МБ, файлов: {count})")
    print("Дальше — docs/18-tz-day.md, раздел 6: скопировать на другой компьютер, распаковать, py scripts\\setup.py.")
    return finish(verify(out, web) if args.check else True)


if __name__ == "__main__":
    sys.exit(main())
