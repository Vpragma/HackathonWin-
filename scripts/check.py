"""Единая проверка проекта: линтер, тесты, сборка интерфейса, сценарии на заглушке, язык, кодировка, ключи.

    py scripts/check.py                     # всё
    py scripts/check.py --zone dev-agent    # только зона роли (можно несколько --zone)
    py scripts/check.py --list              # какие зоны есть и что в них проверяется
    py scripts/check.py --strict            # «не подготовлено» (нет .venv, npm install, ruff) — это ошибка
    py scripts/check.py --e2e               # плюс браузерные тесты (маркер browser и npm run test:e2e)
    py scripts/check.py --no-site           # без браузерного теста публичной сборки (он идёт в полной проверке всегда)
    py scripts/check.py -v                  # полный вывод каждого шага
    py scripts/check.py --summary           # плюс сводка одной строкой для STATUS и таблица в work/CHECK.md

Чего ещё нет в проекте, проверка пропускает с пометкой SKIP, а не падает.
Граница безопасности (pytest -m security): в полной проверке — по всему проекту, с --zone — только по зоне.
Python берётся из .venv, если он есть. Настоящая модель не вызывается: AGENT_LLM_PROVIDER=stub,
тесты с маркером live_llm исключены. Последняя строка вывода — CHECK=OK или CHECK=FAIL.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT

# --- Что считается чем ------------------------------------------------------------------------------
SKIP_DIRS = {
    ".git",
    ".venv",
    ".cache",
    ".claude",
    ".vscode",
    "node_modules",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "test-results",
    "playwright-report",
    "data",
    "logs",
}
TEXT_EXT = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json", ".css", ".scss", ".html", ".svg",
    ".yaml", ".yml", ".toml", ".txt", ".csv", ".sql", ".md", ".bat", ".cmd", ".ps1", ".sh", ".ini", ".cfg",
}  # fmt: skip
BINARY_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff", ".woff2", ".ttf", ".otf", ".db",
    ".sqlite", ".xlsx", ".zip",
}  # fmt: skip
LANG_EXT = TEXT_EXT - {".md", ".bat", ".cmd", ".ps1", ".sh"}  # в документах для команды термины объясняются
TEST_DIR_NAMES = {"tests", "test", "__tests__", "e2e", "cassettes", "fixtures"}
TEST_FILE_RE = re.compile(r"(^test_.*\.py$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$|^conftest\.py$)")

# Российские термины, которых не должно быть в продукте. К ним добавляются термины из texts/banned_terms.txt.
# Строку с пометкой lang-ok проверка пропускает: так помечают места, где термин нужен (например, в фильтре).
DEFAULT_BANNED = ("ИНН", "КПП", "ФНС", "ИФНС", "СБП", "УСН", "ОГРН", "ОГРНИП", "ЕГРЮЛ", "ЕГРИП")  # lang-ok
LANG_OK_MARK = "lang-ok"

SECRET_PATTERNS = (
    ("ключ Anthropic", re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}")),
    ("закрытый ключ", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("токен Telegram-бота", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b")),
)

PYTEST_MARKERS = "not live_llm and not browser"
PYTEST_MARKERS_E2E = "not live_llm"
WEB_SCRIPTS = ("lint", "typecheck", "test", "build")
WEB_E2E_SCRIPTS = ("test:e2e", "e2e")
# Публичная сборка глазами гостя: кнопки под ответами, разговор, подпись, списки, печать. Идёт в полной проверке всегда:
# именно этого не ловили остальные проверки (круг живых проверяющих 30.11.2026). С --e2e входит в test:e2e.
WEB_SITE_SCRIPT = "test:site"
# Предел шага бережёт от зависания, а не от медленной машины. Весь apps/agent идёт одним шагом, и прежних 20 минут
# на занятом компьютере ему не хватает: проверка падала бы по тайм-ауту без единого красного теста.
PYTEST_LIMIT = 5400
# Тяжёлые шаги (pytest, граница безопасности, сценарии) идут одновременно, состав проверок тот же: одним процессом
# полная проверка занимала около двух часов. Интерфейс — после них: браузерные проверки чувствительны к занятой машине.
JOBS = max(1, min(6, (os.cpu_count() or 2) - 2))
SHARDED = {"apps/agent": 5}  # самый большой каталог тестов делится по файлам на столько частей
# Проверки пределов во времени («восемь сообщений разом — проходит одно») — после остальных, в тишине: рядом
# с пятью другими процессами сам ответ идёт дольше паузы между сообщениями, и предел честно пропускает следующее.
# Тесты те же, ни один не пропущен.
ALONE = ("evals/attacks/test_site_blackbox.py",)
EVALS_LIMIT = 5400
WEB_LIMIT = 1800


# --- Зоны -------------------------------------------------------------------------------------------
@dataclass
class Zone:
    name: str
    title: str
    py: list[str] = field(default_factory=list)  # ruff + pytest
    web: list[str] = field(default_factory=list)  # npm-скрипты
    lang: list[str] = field(default_factory=list)  # языковой поиск и кодировка
    evals: bool = False  # раннер сценариев на заглушке
    texts: bool = False  # JSON в texts/ читается
    secrets: bool = False  # ключей нет в файлах, .env не в git
    security: bool = False  # граница безопасности: pytest -m security по всему проекту отдельной строкой
    exclude: list[str] = field(default_factory=list)  # подкаталоги внутри py/lang, которые принадлежат другим зонам

    def excluded(self, path: Path) -> bool:
        rel_path = hw.rel(path)
        return any(rel_path == ex or rel_path.startswith(ex + "/") for ex in self.exclude)

    def ignores(self, base: str) -> list[str]:
        """Параметры pytest --ignore для чужих подкаталогов внутри base."""
        return [f"--ignore={ex}" for ex in self.exclude if ex.startswith(base + "/")]


def discover_apps(kind: str) -> list[str]:
    apps = ROOT / "apps"
    if not apps.is_dir():
        return []
    found = []
    for child in sorted(apps.iterdir()):
        if not child.is_dir() or skip_dir(child.name):
            continue
        if kind == "web" and (child / "package.json").is_file():
            found.append(f"apps/{child.name}")
        if kind == "py" and any(iter_files(child, {".py"})):
            found.append(f"apps/{child.name}")
    return found


AGENT_WAVE2 = ["apps/agent/tools/wave2", "apps/agent/gateway/wave2"]
DEVOPS_IN_AGENT = ["apps/agent/explain/views"]
CHANNELS = ["apps/mcp", "apps/telegram"]


def zones() -> dict[str, Zone]:
    full = Zone(
        "all",
        "весь проект",
        py=[*discover_apps("py"), "texts", "tests", "evals", "scripts", "conftest.py"],
        web=discover_apps("web"),
        lang=["apps", "texts"],
        evals=True,
        texts=True,
        secrets=True,
        security=True,
    )
    return {
        "all": full,
        "common": Zone("common", "общие контракты", py=["apps/common", "conftest.py"], lang=["apps/common"],
                       security=True),
        # Р-45: вторая волна операций в apps/agent — зона dev-bank; Р-46: объяснение и каналы — зона devops.
        "dev-agent": Zone("dev-agent", "ядро помощника", py=["apps/agent"], lang=["apps/agent"], security=True,
                          exclude=[*AGENT_WAVE2, *DEVOPS_IN_AGENT]),
        "dev-bank": Zone("dev-bank", "имитации банка и вторая волна операций",
                         py=["apps/mockbank", "apps/mockbank-b", "apps/registry", *AGENT_WAVE2],
                         lang=["apps/mockbank", "apps/mockbank-b", "apps/registry", *AGENT_WAVE2], security=True),
        "dev-web": Zone("dev-web", "интерфейс и админ-панель", web=["apps/web", "apps/admin"],
                        lang=["apps/web", "apps/admin"]),
        "designer": Zone("designer", "дизайн-система", web=["apps/web"], lang=["apps/web/src/design"]),
        "tester": Zone("tester", "тесты и сценарии", py=["tests", "evals"], evals=True, security=True),
        "security-tester": Zone("security-tester", "атаки", py=["evals/attacks"], evals=True, security=True),
        "editor": Zone("editor", "тексты", py=["texts"], lang=["texts"], texts=True),
        "devops": Zone("devops", "служебные скрипты, объяснение, каналы", py=["scripts", *DEVOPS_IN_AGENT, *CHANNELS],
                       lang=["scripts", *DEVOPS_IN_AGENT, *CHANNELS], secrets=True, security=True),
    }  # fmt: skip


ZONE_ALIASES = {
    "agent": "dev-agent",
    "bank": "dev-bank",
    "web": "dev-web",
    "lead": "common",
    "texts": "editor",
    "scripts": "devops",
    "evals": "tester",
    "attacks": "security-tester",
    "design": "designer",
}


def merge_zones(names: list[str]) -> Zone:
    table = zones()
    picked: list[Zone] = []
    for raw in names:
        key = ZONE_ALIASES.get(raw, raw)
        if key not in table:
            raise KeyError(raw)
        picked.append(table[key])
    if len(picked) == 1:
        return picked[0]

    def union(attr: str) -> list[str]:
        out: list[str] = []
        for z in picked:
            for item in getattr(z, attr):
                if item not in out:
                    out.append(item)
        return out

    return Zone(
        "+".join(z.name for z in picked),
        ", ".join(z.title for z in picked),
        py=union("py"),
        web=union("web"),
        lang=union("lang"),
        evals=any(z.evals for z in picked),
        texts=any(z.texts for z in picked),
        secrets=any(z.secrets for z in picked),
        security=any(z.security for z in picked),
        # Чужое для одной зоны может быть своим для другой: исключаем только то, что не выбрано ни одной.
        exclude=[ex for ex in union("exclude") if ex not in union("py")],
    )


# --- Обход файлов -----------------------------------------------------------------------------------
def skip_dir(name: str) -> bool:
    """Служебные, собранные и чужие каталоги не проверяем: dist, dist-mock, node_modules, .venv…"""
    return name in SKIP_DIRS or name.startswith(("dist-", ".env"))


def iter_files(base: Path, exts: set[str] | None = None) -> Iterator[Path]:
    if base.is_file():
        if exts is None or base.suffix.lower() in exts:
            yield base
        return
    if not base.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if not skip_dir(d))
        for name in sorted(filenames):
            if name == ".env" or (name.startswith(".env.") and name != ".env.sample"):
                continue  # файл с ключом человека не открываем никогда
            path = Path(dirpath) / name
            if exts is None or path.suffix.lower() in exts:
                yield path


def is_test_path(path: Path) -> bool:
    if TEST_FILE_RE.search(path.name):
        return True
    try:
        parts = path.resolve().relative_to(ROOT).parts
    except ValueError:
        parts = path.parts
    return any(p in TEST_DIR_NAMES for p in parts[:-1])


def find_secrets(base: Path) -> tuple[int, list[str]]:
    """Похожие на ключи строки в файлах и в собранном интерфейсе. Само значение никогда не выводится."""
    problems: list[str] = []
    count = 0
    for f in iter_files(base, None):
        if "work/board" in hw.rel(f) or f.suffix.lower() in BINARY_EXT:
            continue
        count += 1
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for label, rx in SECRET_PATTERNS:
            for m in rx.finditer(text):
                lineno = text.count("\n", 0, m.start()) + 1
                problems.append(f"{hw.rel(f)}:{lineno}: похоже на {label} (значение не показываю)")
    # Собранный интерфейс обходом выше не виден (dist пропускается), а ключей в сборке быть не должно.
    apps = base / "apps"
    for dist in sorted(apps.glob("*/dist*")) if apps.is_dir() else []:
        for f in dist.rglob("*"):
            if f.is_file() and f.suffix.lower() in {".js", ".html", ".css", ".json", ".map", ".txt"}:
                text = f.read_text(encoding="utf-8", errors="ignore")
                if any(rx.search(text) for _, rx in SECRET_PATTERNS) or "AGENT_CLAUDE_API_KEY" in text:
                    problems.append(f"{hw.rel(f)}: в сборке есть ключ или имя переменной ключа")
    return count, problems


def has_tests(base: Path) -> bool:
    return any(TEST_FILE_RE.search(p.name) and p.name != "conftest.py" for p in iter_files(base, {".py"}))


# --- Шаги -------------------------------------------------------------------------------------------
@dataclass
class StepResult:
    status: str  # OK | FAIL | SKIP
    name: str
    note: str = ""
    output: str = ""
    seconds: float = 0.0


class Checker:
    def __init__(self, zone: Zone, *, strict: bool, e2e: bool, verbose: bool, site: bool = True) -> None:
        self.zone = zone
        self.site = site and zone.name == "all"
        self.strict = strict
        self.e2e = e2e
        self.verbose = verbose
        self.results: list[StepResult] = []
        self.python, self.has_venv = hw.tools_python()
        self.env = hw.base_env({"AGENT_LLM_PROVIDER": "stub", "CI": "1"})
        self._modules: dict[str, bool] = {}
        self._later: list[tuple[str, Callable[[], StepResult]]] | None = None  # собираем шаги, чтобы пустить вместе
        self._lock = threading.Lock()

    @contextmanager
    def together(self) -> Iterator[None]:
        """Шаги внутри блока пускаются одновременно (не больше JOBS), итог каждого печатается по готовности."""
        if JOBS < 2:
            yield
            return
        self._later = []
        try:
            yield
        finally:
            steps, self._later = self._later, None
            with ThreadPoolExecutor(max_workers=JOBS) as pool:
                for job in [pool.submit(self._run_step, name, fn) for name, fn in steps]:
                    job.result()

    # Вывод
    def record(self, res: StepResult) -> None:
        self.results.append(res)
        badge = {"OK": "[ OK ]", "FAIL": "[FAIL]", "SKIP": "[SKIP]"}[res.status]
        took = f"  ({res.seconds:.1f} с)" if res.seconds >= 0.05 else ""
        note = f" — {res.note}" if res.note else ""
        print(f"{badge} {res.name}{note}{took}", flush=True)
        if res.output and (self.verbose or res.status == "FAIL"):
            text = res.output if self.verbose else hw.tail(res.output, 60)
            for line in text.splitlines():
                print(f"       {line}")
            sys.stdout.flush()

    def not_ready(self, name: str, note: str) -> StepResult:
        """Чего-то не хватает для запуска (зависимости не установлены): SKIP, а с --strict — FAIL."""
        return StepResult("FAIL" if self.strict else "SKIP", name, note)

    def timed(self, name: str, fn: Callable[[], StepResult]) -> None:
        if self._later is not None:
            self._later.append((name, fn))
            return
        self._run_step(name, fn)

    def _run_step(self, name: str, fn: Callable[[], StepResult]) -> None:
        start = time.monotonic()
        try:
            res = fn()
        except Exception as exc:  # шаг проверки упал сам — это ошибка проверки, а не повод молчать
            res = StepResult("FAIL", name, f"шаг проверки упал: {type(exc).__name__}: {exc}")
        res.seconds = time.monotonic() - start
        with self._lock:
            self.record(res)

    def has_module(self, module: str) -> bool:
        if module not in self._modules:
            code = f"import importlib.util,sys; sys.exit(0 if importlib.util.find_spec({module!r}) else 1)"
            res = hw.run_capture([self.python, "-c", code], env=self.env, timeout=60)
            self._modules[module] = res.code == 0
        return self._modules[module]

    def web_scripts(self, scripts: dict[str, str]) -> list[str]:
        """Что из package.json гоняем: линтер, тесты, сборку; в полной проверке — ещё публичную сборку в браузере."""
        wanted = [s for s in WEB_SCRIPTS if s in scripts]
        if "build" in wanted and "typecheck" in wanted and "typecheck" in str(scripts.get("build")):
            wanted.remove("typecheck")  # сборка уже проверяет типы — второй раз не гоняем
        if self.e2e:
            wanted += [s for s in WEB_E2E_SCRIPTS if s in scripts]
        elif self.site and WEB_SITE_SCRIPT in scripts:
            wanted.append(WEB_SITE_SCRIPT)
        return wanted

    # Python
    def existing(self, paths: Iterable[str]) -> list[str]:
        return [p for p in paths if (ROOT / p).exists()]

    def step_ruff(self) -> None:
        name = "ruff"
        paths = [p for p in self.existing(self.zone.py) if any(iter_files(ROOT / p, {".py"}))]
        if not paths:
            self.record(StepResult("SKIP", name, "кода на Python в зоне пока нет"))
            return
        if not self.has_venv:
            self.record(self.not_ready(name, "нет .venv (его создаёт lead)"))
            return
        if not self.has_module("ruff"):
            self.record(self.not_ready(name, "ruff не установлен в .venv"))
            return

        args = [self.python, "-m", "ruff", "check", "--no-cache", "--extend-exclude", "scripts/board.py"]
        for ex in self.zone.exclude:
            args += ["--extend-exclude", ex]
        for path in paths:  # по каталогу за раз: сразу видно, чья зона красная
            title = f"{name} · {path}"

            def run(path: str = path, title: str = title) -> StepResult:
                res = hw.run_capture([*args, path], env=self.env, timeout=300)
                if res.code == 0:
                    return StepResult("OK", title, "", res.output)
                found = re.search(r"Found (\d+) error", res.output)
                why = f"замечаний линтера: {found.group(1)}" if found else f"код {res.code}"
                return StepResult("FAIL", title, why, res.output)

            self.timed(title, run)

    def pytest_parts(self, paths: list[str]) -> list[tuple[str, list[str]]]:
        """Что отдать каждому процессу pytest: каталог целиком или его файлы, разложенные поровну по размеру.
        Ни один файл тестов не теряется и не повторяется: части — разбиение списка, и это проверяет тест."""
        parts: list[tuple[str, list[str]]] = []
        for path in paths:
            ignores = self.zone.ignores(path)
            count = SHARDED.get(path, 1) if JOBS > 1 and not ignores else 1
            files = sorted((ROOT / path).rglob("test_*.py"), key=lambda f: -f.stat().st_size) if count > 1 else []
            if len(files) < count * 2:
                parts.append((f"pytest · {path}", [path, *ignores, *self.alone_ignores([path])]))
                continue
            shares: list[tuple[int, list[str]]] = [(0, []) for _ in range(count)]
            for f in files:
                at = min(range(count), key=lambda i: shares[i][0])
                size, mine = shares[at]
                shares[at] = (size + f.stat().st_size, [*mine, f.relative_to(ROOT).as_posix()])
            parts += [(f"pytest · {path} ({i}/{count})", mine) for i, (_, mine) in enumerate(shares, 1)]
        return parts

    def step_pytest(self) -> None:
        paths = self.existing(self.zone.py)
        with_tests = [p for p in paths if has_tests(ROOT / p)]
        if not with_tests:
            self.record(StepResult("SKIP", "pytest", "тестов в зоне пока нет"))
            return
        if not self.has_venv:
            self.record(self.not_ready("pytest", "нет .venv (его создаёт lead)"))
            return
        if not self.has_module("pytest"):
            self.record(self.not_ready("pytest", "pytest не установлен в .venv"))
            return
        markers = PYTEST_MARKERS_E2E if self.e2e else PYTEST_MARKERS
        for name, targets in self.pytest_parts(with_tests):

            def run(targets: list[str] = targets, name: str = name) -> StepResult:
                # -q уже стоит в pyproject.toml: второй -q спрятал бы итоговую строку «N passed».
                args = [self.python, "-m", "pytest", *targets, "-p", "no:cacheprovider"]
                args += ["-m", markers]
                res = hw.run_capture(args, env=self.env, timeout=PYTEST_LIMIT)
                if res.code == 0:
                    return StepResult("OK", name, summary_line(res.output), res.output)
                if res.code == 5:
                    return StepResult("SKIP", name, "тесты не найдены или все исключены маркерами", res.output)
                why = "тайм-аут" if res.timed_out else summary_line(res.output) or f"код {res.code}"
                return StepResult("FAIL", name, why, res.output)

            self.timed(name, run)

    def alone_files(self, paths: list[str]) -> list[str]:
        """Файлы этой зоны, которые идут после остальных по одному (ALONE). Один процесс — отдельного шага не нужно."""
        if JOBS < 2:
            return []
        return [f for f in ALONE if (ROOT / f).is_file() and any(f.startswith(p.rstrip("/") + "/") for p in paths)]

    def alone_ignores(self, paths: list[str]) -> list[str]:
        return [f"--ignore={f}" for f in self.alone_files(paths)]

    def step_alone(self) -> None:
        if not self.has_venv or not self.has_module("pytest"):
            return  # об этом уже сказал шаг pytest
        for path in self.alone_files(self.existing(self.zone.py)):
            name = f"pytest · {path} (после остальных)"

            def run(path: str = path, name: str = name) -> StepResult:
                args = [self.python, "-m", "pytest", path, "-p", "no:cacheprovider"]
                args += ["-m", PYTEST_MARKERS_E2E if self.e2e else PYTEST_MARKERS]
                res = hw.run_capture(args, env=self.env, timeout=PYTEST_LIMIT)
                why = "тайм-аут" if res.timed_out else summary_line(res.output) or f"код {res.code}"
                return StepResult("OK" if res.code == 0 else "FAIL", name, why, res.output)

            self.timed(name, run)

    def step_security(self) -> None:
        """Тесты с пометкой security отдельной строкой: их нельзя отключать и подгонять.

        Полная проверка гоняет их по всему проекту, проверка зоны — только по каталогам зоны:
        роль не получает красную строку из-за чужой незаконченной работы.
        """
        name = "граница безопасности (pytest -m security)"
        paths = [p for p in self.zone.py if (ROOT / p).is_dir() and has_tests(ROOT / p)]
        if not paths:
            self.record(StepResult("SKIP", name, "тестов пока нет"))
            return
        if not self.has_venv or not self.has_module("pytest"):
            self.record(self.not_ready(name, "нет .venv с pytest"))
            return

        def run() -> StepResult:
            markers = "security and not live_llm" + ("" if self.e2e else " and not browser")
            ignores = [flag for path in paths for flag in self.zone.ignores(path)] + self.alone_ignores(paths)
            args = [self.python, "-m", "pytest", *paths, *ignores, "-p", "no:cacheprovider", "-m", markers]
            res = hw.run_capture(args, env=self.env, timeout=PYTEST_LIMIT)
            if res.code == 0:
                return StepResult("OK", name, summary_line(res.output), res.output)
            if res.code == 5:
                return StepResult("SKIP", name, "тестов с пометкой security пока нет", res.output)
            why = "тайм-аут" if res.timed_out else summary_line(res.output) or f"код {res.code}"
            return StepResult("FAIL", name, why, res.output)

        self.timed(name, run)

    # Интерфейс
    def step_web(self) -> None:
        dirs = self.existing(self.zone.web)
        dirs = [d for d in dirs if (ROOT / d / "package.json").is_file()]
        if not dirs:
            self.record(StepResult("SKIP", "интерфейс", "package.json в зоне пока нет"))
            return
        npm = shutil.which("npm")
        for d in dirs:
            base = ROOT / d
            if npm is None:
                self.record(self.not_ready(f"интерфейс · {d}", "npm не найден"))
                continue
            if not (base / "node_modules").is_dir():
                note = f"зависимости не установлены: npm install --no-audit --no-fund в {d}"
                self.record(self.not_ready(f"интерфейс · {d}", note))
                continue
            try:
                pkg = json.loads((base / "package.json").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                self.record(StepResult("FAIL", f"интерфейс · {d}", f"package.json не читается: {exc}"))
                continue
            scripts = pkg.get("scripts") or {}
            wanted = self.web_scripts(scripts)
            if not wanted:
                self.record(StepResult("SKIP", f"интерфейс · {d}", "в package.json нет lint/typecheck/test/build"))
                continue
            for script in wanted:
                name = f"npm run {script} · {d}"

                def run(script: str = script, name: str = name, base: Path = base) -> StepResult:
                    limit = 2400 if script in (*WEB_E2E_SCRIPTS, WEB_SITE_SCRIPT) else WEB_LIMIT
                    res = hw.run_capture([npm, "run", script], cwd=base, env=self.env, timeout=limit)
                    found = VITEST_COUNT_RE.findall(res.output) if script == "test" else []
                    note = f"тесты: {found[-1].strip()}" if found else ""
                    if res.code == 0:
                        return StepResult("OK", name, note, res.output)
                    return StepResult("FAIL", name, "тайм-аут" if res.timed_out else f"код {res.code}", res.output)

                self.timed(name, run)

    # Сценарии
    def step_evals(self) -> None:
        runner = ROOT / "evals" / "run.py"
        if not runner.is_file():
            self.record(StepResult("SKIP", "сценарии на заглушке", "раннера evals/run.py пока нет"))
            return
        if not self.has_venv:
            self.record(self.not_ready("сценарии на заглушке", "нет .venv (его создаёт lead)"))
            return

        def run() -> StepResult:
            env = dict(self.env, HW_EVALS_MODE="stub")
            res = hw.run_capture([self.python, str(runner)], env=env, timeout=EVALS_LIMIT)
            if res.code == 0:
                return StepResult("OK", "сценарии на заглушке", summary_line(res.output), res.output)
            why = "тайм-аут" if res.timed_out else f"код {res.code}"
            return StepResult("FAIL", "сценарии на заглушке", why, res.output)

        self.timed("сценарии на заглушке", run)

    # Язык и кодировка
    def lang_files(self) -> list[Path]:
        files: list[Path] = []
        for p in self.existing(self.zone.lang):
            for f in iter_files(ROOT / p, LANG_EXT):
                if is_test_path(f) or f.name == "banned_terms.txt" or self.zone.excluded(f):
                    continue
                files.append(f)
        return files

    def step_lang(self) -> None:
        name = "язык: российских терминов нет"
        if not self.existing(self.zone.lang):
            self.record(StepResult("SKIP", name, "проверять пока нечего"))
            return

        def run() -> StepResult:
            terms, source = banned_terms()
            pattern = terms_regex(terms)
            hits: list[str] = []
            files = self.lang_files()
            for f in files:
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for lineno, line in enumerate(text.splitlines(), 1):
                    if LANG_OK_MARK in line:
                        continue
                    for m in pattern.finditer(line):
                        hits.append(f"{hw.rel(f)}:{lineno}: «{m.group(0)}»")
            note = f"{len(files)} файлов, терминов {len(terms)} ({source})"
            if hits:
                shown = hits[:40] + ([f"… и ещё {len(hits) - 40}"] if len(hits) > 40 else [])
                fix = "Замени термин белорусским (texts/banned_terms.txt) или, если он нужен, пометь строку lang-ok."
                return StepResult("FAIL", name, f"найдено {len(hits)}; {note}", "\n".join([*shown, fix]))
            return StepResult("OK", name, note)

        self.timed(name, run)

    def step_encoding(self) -> None:
        name = "кодировка: UTF-8 без BOM"
        bases = self.existing(self.zone.lang)
        if self.zone.name == "all":
            bases = self.existing(["apps", "texts", "tests", "evals", "scripts", "docs", "work"])
        if not bases:
            self.record(StepResult("SKIP", name, "проверять пока нечего"))
            return

        def run() -> StepResult:
            bad: list[str] = []
            count = 0
            for b in bases:
                for f in iter_files(ROOT / b, TEXT_EXT):
                    if self.zone.excluded(f):
                        continue
                    if "work/board" in hw.rel(f):
                        continue
                    count += 1
                    try:
                        raw = f.read_bytes()
                    except OSError:
                        continue
                    if raw.startswith(b"\xef\xbb\xbf"):
                        bad.append(f"{hw.rel(f)}: BOM в начале файла")
                        continue
                    try:
                        raw.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        bad.append(f"{hw.rel(f)}: не UTF-8 (байт {exc.start})")
            if bad:
                return StepResult("FAIL", name, f"{len(bad)} файлов", "\n".join(bad[:60]))
            return StepResult("OK", name, f"{count} файлов")

        self.timed(name, run)

    def step_texts(self) -> None:
        checker = ROOT / "texts" / "check_texts.py"
        if checker.is_file():
            name = "тексты: проверка редактора (texts/check_texts.py)"

            def run_checker() -> StepResult:
                res = hw.run_capture([self.python, str(checker)], env=self.env, timeout=300)
                if res.code == 0:
                    return StepResult("OK", name, "", res.output)
                return StepResult("FAIL", name, "тайм-аут" if res.timed_out else f"код {res.code}", res.output)

            self.timed(name, run_checker)
            return
        name = "тексты: JSON читается"
        base = ROOT / "texts"
        files = list(iter_files(base, {".json"})) if base.is_dir() else []
        if not files:
            self.record(StepResult("SKIP", name, "файлов texts/*.json пока нет"))
            return

        def run() -> StepResult:
            bad = []
            for f in files:
                try:
                    json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    bad.append(f"{hw.rel(f)}: {exc}")
            if bad:
                return StepResult("FAIL", name, f"{len(bad)} из {len(files)}", "\n".join(bad))
            return StepResult("OK", name, f"{len(files)} файлов")

        self.timed(name, run)

    # Ключи
    def step_secrets(self) -> None:
        name = "ключи: нет в файлах и в git"

        def run() -> StepResult:
            count, problems = find_secrets(ROOT)
            sample = ROOT / ".env.sample"
            if sample.is_file():
                for lineno, line in enumerate(sample.read_text(encoding="utf-8-sig").splitlines(), 1):
                    key, sep, value = line.partition("=")
                    if sep and re.search(r"(KEY|TOKEN|SECRET|PASSWORD)", key) and value.strip():
                        problems.append(f".env.sample:{lineno}: у {key.strip()} есть значение — в образце пусто")
            git = shutil.which("git")
            if git and (ROOT / ".git").exists():
                git_args = [git, "-c", "safe.directory=*", "ls-files", "--", ".env", ".env.*", "**/.env"]
                res = hw.run_capture(git_args, env=self.env, timeout=60)
                tracked = [x for x in res.output.split() if x and x != ".env.sample"]
                if res.code == 0 and tracked:
                    problems.append(f"в git лежат файлы настроек с ключами: {', '.join(tracked)}")
            if problems:
                return StepResult("FAIL", name, f"{len(problems)} находок", "\n".join(problems[:60]))
            return StepResult("OK", name, f"{count} файлов")

        self.timed(name, run)

    def step_journal(self) -> None:
        """Журнал помощника цел (docs/15, раздел 3, пункт 6): цепочка отпечатков и якоря — на рабочих данных."""
        name = "журнал помощника: цепочка отпечатков цела"
        data = Path(os.environ.get("HW_DATA_DIR") or ROOT / "data")
        journal_db = data / "agent" / "journal.db"

        def run() -> StepResult:
            if not journal_db.exists():
                return StepResult("SKIP", name, "журнала ещё нет")
            code = (
                "from pathlib import Path; from apps.agent.obs.journal import Journal; "
                f"j = Journal(Path(r'{journal_db.parent}'), anchor_dir=Path(r'{data / 'anchors'}')); "
                "r = j.verify(set_anchor=False); "
                "print(r.records, r.ok, r.breach.seq if r.breach else '', r.breach.kind if r.breach else ''); "
                "raise SystemExit(0 if r.ok else 1)"
            )
            res = hw.run_capture([self.python, "-c", code], env=self.env, timeout=120)
            out = res.output.strip().splitlines()[-1] if res.output.strip() else ""
            if res.code == 0:
                return StepResult("OK", name, f"записей: {out.split()[0] if out else '?'}")
            return StepResult("FAIL", name, out or "проверка не прошла", res.output[-2000:])

        self.timed(name, run)

    # Всё вместе
    def run_all(self) -> bool:
        print(f"== Проверка: {self.zone.title} ({self.zone.name}) ==")
        venv_note = "из .venv" if self.has_venv else "системный — .venv нет"
        print(f"Python: {venv_note}; модель: заглушка (AGENT_LLM_PROVIDER=stub)")
        if self.zone.py:
            self.step_ruff()
        with self.together():  # самые долгие одиночные шаги — первыми: иначе они доигрывают одни после всех частей
            if self.zone.evals:
                self.step_evals()
            if self.zone.security:
                self.step_security()
            if self.zone.py:
                self.step_pytest()
        if self.zone.py:
            self.step_alone()
        if self.zone.web:
            self.step_web()
        if self.zone.lang:
            self.step_lang()
            self.step_encoding()
        if self.zone.texts:
            self.step_texts()
        if self.zone.secrets:
            self.step_secrets()
        if self.zone.py:
            self.step_journal()
        ok = sum(r.status == "OK" for r in self.results)
        fail = sum(r.status == "FAIL" for r in self.results)
        skip = sum(r.status == "SKIP" for r in self.results)
        print(f"Итог: OK {ok}, FAIL {fail}, SKIP {skip}")
        if fail:
            print("Не прошли: " + "; ".join(r.name for r in self.results if r.status == "FAIL"))
        return fail == 0


# --- Сводка для STATUS (--summary) ------------------------------------------------------------------
CHECK_MD = ROOT / "work" / "CHECK.md"
EVALS_REPORT = ROOT / "evals" / "reports" / "latest.json"
PYTEST_COUNT_RE = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)\b")
VITEST_COUNT_RE = re.compile(r"Tests\s+(.+?)\s*\(\d+\)")


@dataclass
class Totals:
    passed: int = 0
    failed: int = 0
    skipped: int = 0

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.skipped


def count_tests(results: list[StepResult]) -> Totals:
    """Тесты по итоговым строкам pytest (шаги «pytest · …») и vitest (шаги «npm run test · …»)."""
    totals = Totals()
    for res in results:
        if res.name.startswith("pytest ·"):
            line = summary_line(res.output)
            for num, kind in PYTEST_COUNT_RE.findall(line):
                n = int(num)
                if kind == "passed" or kind == "xpassed":
                    totals.passed += n
                elif kind in ("failed", "error", "errors"):
                    totals.failed += n
                else:
                    totals.skipped += n
        elif res.name.startswith("npm run test ·"):
            found = VITEST_COUNT_RE.findall(res.output)
            for num, kind in re.findall(r"(\d+) (passed|failed|skipped)", found[-1] if found else ""):
                setattr(totals, kind, getattr(totals, kind) + int(num))
    return totals


def count_scenarios(path: Path = EVALS_REPORT) -> Totals | None:
    """Сценарии по последнему отчёту раннера: pass / fail / skip."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    totals = Totals()
    for item in data.get("results") or []:
        status = (item or {}).get("status")
        if status == "pass":
            totals.passed += 1
        elif status == "skip":
            totals.skipped += 1
        else:
            totals.failed += 1
    return totals


def summary_text(checker: Checker, ok: bool) -> str:
    """Одна строка для work/STATUS.md: тесты, сценарии, сборка, итог."""
    tests = count_tests(checker.results)
    parts = [f"Тестов {tests.total}: прошло {tests.passed}, упало {tests.failed}, пропущено {tests.skipped}"]
    evals_ran = any(r.name == "сценарии на заглушке" and r.status != "SKIP" for r in checker.results)
    scenarios = count_scenarios() if evals_ran else None
    if scenarios is not None:
        parts.append(
            f"сценариев {scenarios.total}: пройдено {scenarios.passed}, провалено {scenarios.failed}, "
            f"пропущено {scenarios.skipped}"
        )
    builds = [r for r in checker.results if r.name.startswith("npm run build")]
    if builds:
        parts.append("сборка интерфейса " + ("OK" if all(r.status == "OK" for r in builds) else "не прошла"))
    security = [r for r in checker.results if r.name.startswith("граница безопасности")]
    if security:
        sec = Totals()
        for num, kind in PYTEST_COUNT_RE.findall(security[0].note):
            if kind in ("passed", "failed"):
                setattr(sec, kind, getattr(sec, kind) + int(num))
        detail = f" (тестов {sec.passed + sec.failed}, упало {sec.failed})" if sec.passed + sec.failed else ""
        parts.append(f"граница безопасности {security[0].status}{detail}")
    fails = [r.name for r in checker.results if r.status == "FAIL"]
    if fails:
        parts.append("не прошли: " + "; ".join(fails))
    return "; ".join(parts) + f". Итог {'CHECK=OK' if ok else 'CHECK=FAIL'}."


def write_check_md(checker: Checker, line: str) -> None:
    now = datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")
    rows = [f"| {r.name} | {r.status} | {r.note.replace('|', '/')} |" for r in checker.results]
    text = "\n".join(
        [
            "# Последняя проверка",
            "",
            f"> `py scripts/check.py --summary` · {now} · {checker.zone.title} (`{checker.zone.name}`).",
            "> Файл пишет проверка, руками не правится.",
            "",
            f"**Одной строкой:** {line}",
            "",
            "| Шаг | Итог | Подробности |",
            "|---|---|---|",
            *rows,
            "",
        ]
    )
    CHECK_MD.write_text(text, encoding="utf-8")


# --- Вспомогательное --------------------------------------------------------------------------------
SUMMARY_RE = re.compile(r"\b\d+ (passed|failed|error|errors|skipped|deselected)\b")


def summary_line(output: str) -> str:
    """Короткая строка итога из вывода pytest/раннера: последняя строка с числами прошедших и упавших."""
    for line in reversed(output.strip().splitlines()):
        if SUMMARY_RE.search(line):
            return line.strip().strip("=").strip()[:160]
    return ""


SPLIT_RE = re.compile(r"\s*(?:→|->|—|–|=>|=|\||\t|;|:)\s*")
LEVELS = {"ban", "brand", "style"}
SCAN_LEVELS = {"ban", "brand"}  # style (канцелярит) проверяет texts/check_texts.py только в текстах продукта
MODES = {"word-cs", "word-ci", "sub-ci"}


@dataclass(frozen=True)
class Term:
    text: str
    mode: str  # word-cs — целое слово с учётом регистра; word-ci — без учёта; sub-ci — подстрока без учёта


def parse_banned_file(text: str) -> list[Term]:
    """Термины из texts/banned_terms.txt.

    Формат редактора: «уровень | термин | сравнение | замена | пояснение»; берём уровни ban и brand.
    Запасной формат: «термин → замена» — берётся левая часть.
    """
    terms: list[Term] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if " | " in line:
            parts = [p.strip() for p in line.split(" | ")]
            if len(parts) >= 3 and parts[0] in LEVELS:
                level, term, mode = parts[0], parts[1], parts[2]
                if level in SCAN_LEVELS and mode in MODES and term:
                    terms.append(Term(term, mode))
                continue
        line = line.lstrip("-*• ").strip()
        left = SPLIT_RE.split(line, maxsplit=1)[0]
        for term in re.split(r"\s*[,/]\s*", left):
            term = term.strip().strip("«»\"'`")
            if 2 <= len(term) <= 40 and re.search(r"[А-Яа-яЁё]", term):
                terms.append(Term(term, "word-cs" if term.isupper() else "word-ci"))
    return terms


def banned_terms() -> tuple[list[Term], str]:
    terms = [Term(t, "word-cs") for t in DEFAULT_BANNED]
    source = "встроенный список"
    path = ROOT / "texts" / "banned_terms.txt"
    if path.is_file():
        known = {t.text for t in terms}
        for t in parse_banned_file(path.read_text(encoding="utf-8-sig")):
            if t.text not in known:
                terms.append(t)
                known.add(t.text)
        source = "встроенный список и texts/banned_terms.txt"
    return terms, source


def terms_regex(terms: list[Term]) -> re.Pattern[str]:
    """Один шаблон на все термины с учётом способа сравнения каждого."""

    def alt(mode: str) -> str:
        words = sorted({t.text for t in terms if t.mode == mode}, key=len, reverse=True)
        return "|".join(map(re.escape, words))

    parts = []
    if cs := alt("word-cs"):
        parts.append(rf"(?<!\w)(?:{cs})(?!\w)")
    if ci := alt("word-ci"):
        parts.append(rf"(?i:(?<!\w)(?:{ci})(?!\w))")
    if sub := alt("sub-ci"):
        parts.append(rf"(?i:{sub})")
    return re.compile("|".join(parts) if parts else r"(?!x)x")


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Единая проверка проекта", add_help=True)
    parser.add_argument("--zone", action="append", default=[], help="зона роли: dev-agent, dev-bank, … (см. --list)")
    parser.add_argument("--list", action="store_true", help="показать зоны и выйти")
    parser.add_argument("--strict", action="store_true", help="неподготовленное окружение — ошибка, а не пропуск")
    parser.add_argument("--e2e", action="store_true", help="добавить браузерные тесты")
    parser.add_argument("--no-site", action="store_true", help="без браузерного теста публичной сборки")
    parser.add_argument("-v", "--verbose", action="store_true", help="полный вывод каждого шага")
    parser.add_argument("--summary", action="store_true", help="сводка одной строкой для STATUS и work/CHECK.md")
    args = parser.parse_args(argv)

    if args.list:
        for z in zones().values():
            parts = []
            for label, value in (("python", z.py), ("интерфейс", z.web), ("язык", z.lang), ("кроме", z.exclude)):
                if value:
                    parts.append(f"{label}: {', '.join(value)}")
            flags = (
                ("сценарии", z.evals),
                ("texts", z.texts),
                ("ключи", z.secrets),
                ("граница безопасности", z.security),
            )
            for label, flag in flags:
                if flag:
                    parts.append(label)
            print(f"{z.name:16} {z.title}: " + "; ".join(parts))
        print("CHECK=OK")
        return 0

    try:
        zone = merge_zones(args.zone or ["all"])
    except KeyError as exc:
        print(f"Неизвестная зона {exc}. Есть: {', '.join(zones())}")
        print("CHECK=FAIL")
        return 2

    checker = Checker(zone, strict=args.strict, e2e=args.e2e, verbose=args.verbose, site=not args.no_site)
    ok = checker.run_all()
    if args.summary:
        line = summary_text(checker, ok)
        write_check_md(checker, line)
        print(f"Сводка: {line}")
        print(f"Записано: {hw.rel(CHECK_MD)}")
    print("CHECK=OK" if ok else "CHECK=FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
