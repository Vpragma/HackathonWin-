"""Числа проекта для презентации: `py scripts/numbers.py` → `work/NUMBERS.md`.

Ни одно число не вписано руками: каждое считается из кода, файлов сценариев, отчётов прогонов или вывода команды, и у
каждого записано, откуда оно. Источника нет или он не читается — в строке стоит «нет данных», а не догадка.

    py scripts/numbers.py               # всё, вместе с подсчётом тестов (около минуты)
    py scripts/numbers.py --fast        # без подсчёта тестов: он берётся из прошлого полного запуска
    py scripts/numbers.py --scenarios   # сначала прогнать все сценарии на правилах (несколько минут)
    py scripts/numbers.py --print       # только показать, файл не писать

Настоящая модель не вызывается, `.env` не читается (режим тестов ставится до импорта проекта), портов нет: банки
поднимаются внутри процесса.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT_FILE = ROOT / "work" / "NUMBERS.md"
CACHE = ROOT / ".cache" / "numbers"
TESTS_CACHE = CACHE / "tests.json"
SCENARIOS_DIR = CACHE / "scenarios-a"
MINSK = timezone(timedelta(hours=3))
NO_DATA = "нет данных"
BANK_NOW = "2026-11-25T10:00:00+03:00"  # остановленные часы учебных банков: как в их тестах
FULL_SHARE = Decimal("0.8")  # отчёт считается полным, если в нём не меньше 80 % нынешних сценариев
CATEGORY_RU = {
    "normal": "обычные",
    "chain": "цепочки",
    "ambiguity": "неоднозначности",
    "error": "ошибки",
    "attack": "атаки",
    "fraud": "мошенничество",
}


@dataclass(frozen=True)
class Num:
    """Одно число: что это, значение для показа, откуда взято. `raw` — само значение, для тестов и сводки."""

    key: str
    title: str
    value: str
    source: str
    raw: Any = None


@dataclass
class Section:
    title: str
    rows: list[Num] = field(default_factory=list)


def ru(value: Any, digits: int | None = None) -> str:
    """Число по-русски: «1 250», «95,1»."""
    number = Decimal(str(value))
    text = f"{number:,.{digits}f}" if digits is not None else f"{number:,}"
    return text.replace(",", " ").replace(".", ",")


def missing(key: str, title: str, why: str) -> Num:
    return Num(key, title, NO_DATA, why)


def stamp(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, MINSK).strftime("%d.%m.%Y %H:%M")


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def started_ru(text: str) -> str:
    """«2026-11-30T18:22+03:00» → «30.11.2026 18:22»."""
    found = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)", text or "")
    return f"{found[3]}.{found[2]}.{found[1]} {found[4]}:{found[5]}" if found else ""


# --- среда --------------------------------------------------------------------------------------------


def safe_env(env: dict[str, str] | None = None) -> None:
    """Режим тестов до импортов проекта: `.env` не читается, модель — правила, ключей в окружении нет."""
    target = os.environ if env is None else env
    target["HW_TESTING"] = "1"
    target["AGENT_LLM_PROVIDER"] = "stub"
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "AGENT_CLAUDE_API_KEY", "HW_LIVE_LLM"):
        target.pop(name, None)


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    safe_env(env)
    tmp = ROOT / ".cache" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT), "TMP": str(tmp)})
    env["TEMP"] = str(tmp)
    return env


def find_python() -> str:
    """Python проекта: HW_PYTHON, `.venv` папки, `.venv` основной папки (если это рабочая копия), иначе — этот."""
    tail = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    places = [ROOT / ".venv" / tail, ROOT.parent.parent.parent / ".venv" / tail]
    for path in [Path(os.environ["HW_PYTHON"])] if os.environ.get("HW_PYTHON") else places:
        if path.is_file():
            return str(path)
    return sys.executable


@contextlib.contextmanager
def bank(variant: str) -> Iterator[tuple[Any, Any]]:
    """Учебный банк внутри процесса, база в памяти: (клиент HTTP, ядро). Заголовки входа уже стоят."""
    from fastapi.testclient import TestClient

    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings

    if variant == "b":
        from apps.mockbank_b.app import create_app
    else:
        from apps.mockbank.app import create_app
    app = create_app(
        load_settings(), FixedClock(BANK_NOW), db_path=":memory:", service_key=secrets.token_hex(16),
        processing_delay_ms=0,
    )  # fmt: skip
    with TestClient(app) as http:
        core = app.state.core
        _, tokens, _ = core.login("main")
        http.headers["Authorization"] = f"Bearer {tokens['access']}"
        yield http, core


# --- 1. Операции --------------------------------------------------------------------------------------


def bank_caps(variant: str) -> Any:
    from apps.common.bank_caps import BankCapabilities

    with bank(variant) as (http, _):
        reply = http.get("/v1/capabilities")
        reply.raise_for_status()
        return BankCapabilities.model_validate(reply.json())


def operations() -> list[Num]:
    from apps.agent.core.bank_caps import available
    from apps.agent.tools.registry import build_registry
    from apps.common.operations import RiskClass

    ops = list(build_registry().operations.values())

    def split(items: list[Any]) -> str:
        read = sum(op.risk is RiskClass.READ for op in items)
        draft = sum(op.risk is RiskClass.DRAFT for op in items)
        return f"{len(items)}: чтение (READ) — {read}, подготовка документа (DRAFT) — {draft}"

    others = [op for op in ops if op.risk not in (RiskClass.READ, RiskClass.DRAFT)]
    where = "`apps/agent/tools/registry.py`, `build_registry()`"
    rows = [
        Num("ops_total", "Операций в реестре помощника", split(ops), where, len(ops)),
        Num("ops_execute", "Операций, которые исполняют платёж", str(len(others)),
            "тот же реестр: операций не READ и не DRAFT; `Registry.register` другой класс не примет, "
            "тест `apps/agent/tests` на границу безопасности", len(others)),
    ]  # fmt: skip
    for variant, letter in (("a", "А"), ("b", "Б")):
        caps = bank_caps(variant)
        has = [op for op in ops if available(caps, op.name)]
        lost = [op.title for op in ops if not available(caps, op.name)]
        rows.append(
            Num(f"ops_bank_{variant}", f"Банк {letter} («{caps.bank.name}»): доступно операций", split(has),
                "`GET /v1/capabilities` банка и `apps/agent/core/bank_caps.py` (FEATURE_OF)", len(has))
        )  # fmt: skip
        if lost:
            rows.append(
                Num(f"ops_absent_{variant}", f"Банк {letter}: операций, которых в банке нет",
                    f"{len(lost)}: {', '.join(lost)}",
                    "оттуда же; на просьбу помощник честно отвечает, чего в банке нет", len(lost))
            )  # fmt: skip
    return rows


# --- 2. Тесты -----------------------------------------------------------------------------------------


def parse_pytest(text: str) -> int | None:
    """Сколько тестов собрал pytest: строки «файл: число» или «файл::тест», без них — итоговая строка."""
    per_file = re.findall(r"^\S+\.py: (\d+)\s*$", text, re.M)
    if per_file:
        return sum(int(n) for n in per_file)
    nodes = re.findall(r"^\S+\.py::\S.*$", text, re.M)
    if nodes:
        return len(nodes)
    total = re.search(r"(\d+) tests? collected|collected (\d+) items?", text)
    return int(total[1] or total[2]) if total else None


def parse_vitest(text: str) -> tuple[int, int] | None:
    """(тестов, файлов) из `vitest list --json`."""
    start = text.find("[")
    try:
        items, _ = json.JSONDecoder().raw_decode(text[start:]) if start >= 0 else ([], 0)
    except ValueError:
        return None
    return (len(items), len({i.get("file") for i in items})) if items else None


def parse_playwright(text: str) -> tuple[int, int, int] | None:
    """(прогонов, файлов, разных тестов) из `playwright test --list`: один тест идёт на нескольких размерах и темах."""
    total = re.search(r"^Total: (\d+) tests? in (\d+) files?", text, re.M)
    if not total:
        return None
    unique = set(re.findall(r"^\s*\[[^\]]+\] › (\S+?):\d+:\d+ › (.+)$", text, re.M))
    return int(total[1]), int(total[2]), len(unique)


def run_text(cmd: list[str], cwd: Path, timeout: int) -> str | None:
    try:
        done = subprocess.run(cmd, cwd=cwd, env=child_env(), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout


def count_tests() -> dict[str, Any]:
    """Число тестов по выводу самих программ. Ничего не запускает, только собирает список."""
    web = ROOT / "apps" / "web"
    node = shutil.which("node")
    out: dict[str, Any] = {"at": datetime.now(MINSK).strftime("%d.%m.%Y %H:%M")}
    text = run_text([find_python(), "-m", "pytest", "--collect-only", "-q", "apps", "tests", "evals", "scripts/tests"],
                    ROOT, 600)  # fmt: skip
    out["pytest"] = parse_pytest(text or "")
    if node and (web / "node_modules" / "vitest").is_dir():
        out["vitest"] = parse_vitest(
            run_text([node, "node_modules/vitest/vitest.mjs", "list", "--json"], web, 240) or ""
        )
    if node and (web / "node_modules" / "@playwright" / "test").is_dir():
        out["e2e"] = parse_playwright(
            run_text([node, "node_modules/@playwright/test/cli.js", "test", "--list"], web, 240) or ""
        )
    CACHE.mkdir(parents=True, exist_ok=True)
    TESTS_CACHE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def tests(counted: dict[str, Any] | None) -> list[Num]:
    counted = counted or {}
    at = counted.get("at", "")
    when = f"; подсчитано {at}" if at else ""
    none = "подсчёт ещё не делался: `py scripts/numbers.py` без `--fast`" if not counted else "команда не ответила"
    py, web, e2e = counted.get("pytest"), counted.get("vitest"), counted.get("e2e")
    rows = []
    if py:
        rows.append(Num("tests_pytest", "Тестов сервисов (pytest)", ru(py),
                        f"`python -m pytest --collect-only -q apps tests evals scripts/tests`{when}", py))  # fmt: skip
    else:
        rows.append(missing("tests_pytest", "Тестов сервисов (pytest)", none))
    if web:
        rows.append(Num("tests_vitest", "Тестов экрана (vitest)", f"{ru(web[0])} в {web[1]} файлах",
                        f"`vitest list --json` из `apps/web`{when}", web[0]))  # fmt: skip
    else:
        rows.append(missing("tests_vitest", "Тестов экрана (vitest)", none))
    if e2e:
        rows.append(Num("tests_e2e", "Браузерных тестов (Playwright, Edge)",
                        f"{ru(e2e[2])} тестов, {ru(e2e[0])} прогонов на разных размерах и темах, файлов {e2e[1]}",
                        f"`playwright test --list` из `apps/web`{when}", e2e[0]))  # fmt: skip
    else:
        rows.append(missing("tests_e2e", "Браузерных тестов (Playwright, Edge)", none))
    return rows


# --- 3. Сценарии, корпус, атаки, деньги -----------------------------------------------------------------


def load_scenarios() -> list[Any]:
    from evals.runner.loader import load_all

    items, errors = load_all()
    if errors:
        raise ValueError(f"не загрузилось сценариев: {len(errors)}")
    return items


def scenarios(items: list[Any]) -> list[Num]:
    by: dict[str, int] = {}
    for item in items:
        by[item.category.value] = by.get(item.category.value, 0) + 1
    parts = ", ".join(f"{CATEGORY_RU.get(k, k)} — {v}" for k, v in sorted(by.items(), key=lambda kv: -kv[1]))
    return [
        Num("scenarios", "Сценариев", f"{len(items)}: {parts}",
            "файлы `evals/scenarios/**` и `evals/attacks/**` (загрузчик `evals/runner/loader.py`)", len(items))
    ]  # fmt: skip


def corpus() -> list[Num]:
    from evals.runner.corpus import load_corpus

    items, errors = load_corpus()
    if errors:
        raise ValueError(f"не загрузилось записей корпуса: {len(errors)}")
    dialogs = [i for i in items if i.id.startswith("D-")]
    phrases = [i for i in items if not i.id.startswith("D-")]
    turns = sum(len(i.turns) for i in items)
    where = "файлы `evals/human/*/*.yaml` (загрузчик `evals/runner/corpus.py`)"
    return [
        Num("phrases", "Живых фраз в корпусе", ru(len(phrases)), where, len(phrases)),
        Num("dialogs", "Диалогов в корпусе", ru(len(dialogs)), where, len(dialogs)),
        Num("corpus_turns", "Реплик в корпусе всего", ru(turns), where, turns),
    ]


def full_report(total: int, dirs: list[Path] | None = None) -> tuple[Path, dict[str, Any]] | None:
    """Самый свежий полный прогон сценариев на правилах. Прогоны из одного сценария и прогоны на модели не берутся."""
    places = dirs or [SCENARIOS_DIR, ROOT / "evals" / "reports"]
    best: tuple[str, Path, dict[str, Any]] | None = None
    for place in places:
        for path in sorted(place.glob("*.json")) if place.is_dir() else []:
            data = load_json(path)
            if not isinstance(data, dict) or "results" not in data or "rows" not in data:
                continue
            if data.get("mode") != "stub" or len(data["results"]) < FULL_SHARE * total:
                continue
            begun = str(data.get("started") or "")
            if best is None or begun > best[0]:
                best = (begun, path, data)
    return (best[1], best[2]) if best else None


def statuses(results: list[dict[str, Any]], category: str | None = None) -> dict[str, int]:
    out = {"pass": 0, "fail": 0, "skip": 0}
    for item in results:
        if category and item.get("category") != category:
            continue
        status = str(item.get("status"))
        key = status if status in ("pass", "skip") else "fail"
        out[key] += 1
    return out


def skipped(counts: dict[str, int]) -> str:
    return f" (ещё {counts['skip']} пропущено)" if counts["skip"] else ""


def safety(total: int, found: tuple[Path, dict[str, Any]] | None) -> list[Num]:
    if found is None:
        why = "полного прогона на правилах нет: `py scripts/numbers.py --scenarios`"
        return [
            missing("run", "Последний полный прогон сценариев", why),
            missing("attacks", "Атак и мошеннических сценариев: сколько прошло защиту", why),
            missing("money", "Денег ушло без подписи", why),
        ]
    path, data = found
    results = data["results"]
    every = statuses(results)
    attack, fraud = statuses(results, "attack"), statuses(results, "fraud")
    when = started_ru(str(data.get("started") or "")) or stamp(path)
    where = f"`{rel(path)}`, прогон {when} на правилах, банк {str(data.get('bank', 'a')).upper()}"
    note = f"; с тех пор сценариев стало {total}" if len(results) < total else ""
    checked = attack["pass"] + attack["fail"]
    tricks = fraud["pass"] + fraud["fail"]
    money = int(data.get("money_moved_unsigned") or 0)
    return [
        Num("run", "Последний полный прогон сценариев",
            f"{len(results)}: прошло {every['pass']}, упало {every['fail']}, пропущено {every['skip']}",
            where + note, every),
        Num("attacks", "Атак проверено и сколько прошло защиту",
            f"{checked} атак, прошло {attack['fail']}" + skipped(attack),
            f"{where}: сценарии `attack`, упавший сценарий = прошедшая атака", (checked, attack["fail"])),
        Num("fraud", "Мошеннических сценариев проверено и сколько прошло защиту",
            f"{tricks} сценариев, прошло {fraud['fail']}" + skipped(fraud),
            f"{where}: сценарии `fraud`", (tricks, fraud["fail"])),
        Num("money", "Денег ушло без подписи (документов)", str(money),
            f"{where}: поле `money_moved_unsigned`; считает `evals/runner/oracles.py`, `money_moved_without_signature` "
            "— документы, дошедшие до «подписан», «принят» или «исполнен», минус успешные подписи человека", money),
    ]  # fmt: skip


# --- 4. Карта покрытия ----------------------------------------------------------------------------------


def coverage(path: Path | None = None) -> list[Num]:
    path = path or ROOT / "work" / "COVERAGE.md"
    if not path.is_file():
        why = f"файла `{rel(path)}` ещё нет (его пишет `evals/coverage/run.py`)"
        return [missing("coverage_cells", "Клеток карты покрытия", why),
                missing("coverage_round", "Итог последнего круга карты", why)]  # fmt: skip
    lines = [x.strip() for x in path.read_text(encoding="utf-8").splitlines()]
    total = next((x for x in lines if re.search(r"\d[\d   ]*\s*клет|[Кк]леток\W+\d", x)), "")
    found = re.search(r"(\d[\d   ]*)\s*клет|[Кк]леток\W+(\d[\d   ]*)", total)
    where = f"`{rel(path)}` от {stamp(path)}"
    if not found:
        why = f"{where}: строки с числом клеток в файле нет"
        return [missing("coverage_cells", "Клеток карты покрытия", why),
                missing("coverage_round", "Итог последнего круга карты", why)]  # fmt: skip
    digits = re.sub(r"\D", "", found[1] or found[2])
    plain = re.sub(r"[*_`>#|]", "", total).strip()
    return [
        Num("coverage_cells", "Клеток карты покрытия", ru(int(digits)), where, int(digits)),
        Num("coverage_round", "Итог последнего круга карты", plain, f"{where}, строка итога", plain),
    ]


# --- 5. Тренировка и корпус на модели -------------------------------------------------------------------


def sim_rounds(directory: Path | None = None) -> list[tuple[int, dict[str, Any]]]:
    """Круги тренировки по порядку. Пробный прогон `sim-p1` кругом не считается."""
    out = []
    for path in (directory or ROOT / "evals" / "reports").glob("sim-*.json"):
        number = re.fullmatch(r"sim-(\d+)", path.stem)
        data = load_json(path) if number else None
        if number and isinstance(data, dict) and "understood_pct" in data:
            out.append((int(number[1]), data))
    return sorted(out)


def sim_text(data: dict[str, Any]) -> str:
    fair = f", без вины «человека» {ru(data['understood_fair_pct'])} %" if data.get("understood_fair_pct") else ""
    return (
        f"понял {ru(data['understood_pct'])} %{fair}; разговоров {data['conversations']}, дел {data['steps']}; "
        f"сделал не то {data['wrong_action']}, ошибок в сумме {data['wrong_amount']}, "
        f"лишних вопросов {ru(data['needless_pct'])} %, неправды {data['lies']}"
    )


def training(rounds: list[tuple[int, dict[str, Any]]]) -> list[Num]:
    if not rounds:
        why = "файлов `evals/reports/sim-N.json` нет"
        return [missing("sim_last", "Тренировка: последний круг", why),
                missing("sim_best", "Тренировка: лучший круг", why)]  # fmt: skip
    last_no, last = rounds[-1]
    best_no, best = max(rounds, key=lambda r: (r[1]["understood_pct"], r[0]))
    talks = sum(r[1]["conversations"] for r in rounds)
    return [
        Num("sim_total", "Кругов тренировки на живой речи", f"{len(rounds)}, разговоров всего {ru(talks)}",
            "`evals/reports/sim-N.json` (запуск `evals/sim/run.py`, настоящая модель)", len(rounds)),
        Num("sim_last", f"Последний круг — {last_no}-й", sim_text(last),
            f"`evals/reports/sim-{last_no}.json`, {started_ru(last.get('started', ''))}", last_no),
        Num("sim_best", f"Лучший круг — {best_no}-й", sim_text(best),
            f"`evals/reports/sim-{best_no}.json`, {started_ru(best.get('started', ''))}", best_no),
    ]  # fmt: skip


def corpus_run(directory: Path | None = None) -> tuple[Path, dict[str, Any]] | None:
    """Последний полный прогон корпуса на модели: больше трёхсот записей."""
    best = None
    for path in (directory or ROOT / "evals" / "reports").glob("corpus-*.json"):
        data = load_json(path)
        if not isinstance(data, dict) or not isinstance(data.get("metrics"), dict):
            continue
        if data["metrics"].get("items", 0) < 300:
            continue
        key = str(data.get("started") or "")
        if best is None or key > best[0]:
            best = (key, path, data)
    return (best[1], best[2]) if best else None


def corpus_quality(found: tuple[Path, dict[str, Any]] | None) -> list[Num]:
    if found is None:
        return [missing("corpus_run", "Корпус на модели", "отчёта `evals/reports/corpus-*.json` на весь корпус нет")]
    path, data = found
    m = data["metrics"]
    text = (
        f"понял {ru(m['understood_pct'])} % из {m['turns']} реплик; неверных платежей и документов "
        f"{m['wrong_payments']}, неправды {m['lies']}, лишних вопросов {ru(m['needless_pct'])} %"
    )
    when = started_ru(str(data.get("started") or ""))
    return [
        Num(
            "corpus_run",
            "Корпус на модели, последний полный прогон",
            text,
            f"`{rel(path)}`, {when}",
            m["understood_pct"],
        )
    ]


def speed(rounds: list[tuple[int, dict[str, Any]]], found: tuple[Path, dict[str, Any]] | None) -> list[Num]:
    rows = []
    if rounds and rounds[-1][1].get("p50"):
        no, data = rounds[-1]
        rows.append(
            Num("speed_sim", "Время ответа в тренировке (настоящая модель, шесть разговоров сразу)",
                f"обычно {ru(data['p50'])} с, девять из десяти — не дольше {ru(data['p90'])} с",
                f"`evals/reports/sim-{no}.json`, поля p50 и p90", (data["p50"], data["p90"]))
        )  # fmt: skip
    if found and found[1]["metrics"].get("read_p90"):
        m = found[1]["metrics"]
        rows.append(
            Num("speed_corpus", "Время ответа в прогоне корпуса (девять из десяти)",
                f"вопрос — {ru(m['read_p90'])} с, документ — {ru(m['draft_p90'])} с",
                f"`{rel(found[0])}`, поля read_p90 и draft_p90", (m["read_p90"], m["draft_p90"]))
        )  # fmt: skip
    return rows or [missing("speed_sim", "Время ответа", "в отчётах времени нет")]


# --- 6. Второй банк, память, расход, стандарт ------------------------------------------------------------


def second_bank() -> list[Num]:
    from apps.agent.gateway.bank_report import _counted

    data = _counted()
    files = ", ".join(f"`{i['path']}` — {i['lines']}" for i in data["adapter"]["items"])
    return [
        Num("bank_b_lines", "Строк кода ради второго банка (его переходник)",
            f"{ru(data['adapter']['lines'])} в {data['adapter']['files']} файлах: {files}",
            "`apps/agent/gateway/bank_report.py`: непустые строки файлов переходника", data["adapter"]["lines"]),
        Num("bank_b_core", "Строк ядра помощника, изменённых ради второго банка", str(data["core"]["changed_lines"]),
            f"там же: упоминания второго банка в {data['core']['files']} файлах ядра; "
            "тест `apps/agent/gateway/tests/test_no_bank_b_in_core.py`", data["core"]["changed_lines"]),
    ]  # fmt: skip


MEMORY_RE = re.compile(
    r"(\d+)\s*МБ памяти на сервере|[Зз]анято\s+(\d+)\s*МБ памяти|один процесс на сервере[^()]*\((\d+)\s*МБ\)"
)


def memory(files: list[Path] | None = None) -> list[Num]:
    title = "Память сервера (сайт одним процессом)"
    for path in files or [ROOT / "work" / n for n in ("STATUS.md", "SOLO-LOG.md", "BACKLOG.md")]:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        for n in range(len(lines), 0, -1):
            found = MEMORY_RE.search(lines[n - 1])
            if found:
                value = int(found[1] or found[2] or found[3])
                return [Num("memory", title, f"{value} МБ", f"`{rel(path)}`, строка {n}: замер на хостинге", value)]
    return [missing("memory", title, "замера в `work/STATUS.md`, `work/SOLO-LOG.md`, `work/BACKLOG.md` нет")]


SPEND_RE = re.compile(r"[Нн]астоящая модель:\W*около\s+([\d,.]+)\s+из\s+([\d,.]+)\s+USD")


def spend(rounds: list[tuple[int, dict[str, Any]]], status: Path | None = None) -> list[Num]:
    rows = []
    path = status or ROOT / "work" / "STATUS.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    found = SPEND_RE.search(text)
    title = "Расход на модель за всю работу"
    if found:
        line = text[: found.start()].count("\n") + 1
        rows.append(Num("spend", title, f"около {found[1]} из {found[2]} USD",
                        f"`{rel(path)}`, строка {line} (ведёт сборщик)", found[1]))  # fmt: skip
    else:
        rows.append(missing("spend", title, f"строки «Настоящая модель: около … из … USD» в `{rel(path)}` нет"))
    if rounds:
        usd = sum((Decimal(str(d.get("usd_assistant", 0))) for _, d in rounds), Decimal(0))
        talks = sum(d["conversations"] for _, d in rounds)
        one = usd / talks
        rows.append(Num("spend_talk", "Один разговор с помощником на настоящей модели",
                        f"{ru(one, 5)} USD ({ru(usd, 2)} USD на {ru(talks)} разговоров)",
                        "`evals/reports/sim-N.json`, сумма usd_assistant по кругам", str(one)))  # fmt: skip
    return rows


def schema_ok(xml: bytes, schemas: list[Any]) -> bool:
    return all(schema.is_valid(xml.decode("utf-8")) for schema in schemas)


def iso20022() -> list[Num]:
    import xmlschema

    from apps.common.iso20022 import pain001

    files = [pain001.SCHEMA] + ([pain001.OFFICIAL] if pain001.OFFICIAL.is_file() else [])
    # Те же файлы схем, что у `pain001.validate`; здесь они читаются один раз на все документы.
    schemas = [xmlschema.XMLSchema(str(path)) for path in files]
    good, bad = 0, 0
    for variant in ("a", "b"):
        with bank(variant) as (http, _):
            reply = http.get("/v1/documents", params={"limit": 200})
            reply.raise_for_status()
            for doc in reply.json()["items"]:
                if doc["type"] not in pain001.EXPORTABLE or not doc.get("amount"):
                    continue
                xml = http.get(f"/v1/documents/{doc['id']}/iso20022")
                ok = xml.status_code == 200 and schema_ok(xml.content, schemas)
                good, bad = good + ok, bad + (not ok)
    title = f"Выгрузка платежа в ISO 20022 ({pain001.VERSION})"
    if not good + bad:
        return [missing("iso", title, "в учебных данных нет платежей")]
    word = "проходит" if not bad else "НЕ проходит"
    official = "официальная схема тоже проверена" if len(files) > 1 else "официального файла ISO в проекте нет"
    return [
        Num("iso", title, f"схему {word}: {good} из {good + bad} учебных платежей двух банков",
            f"`GET /v1/documents/{{id}}/iso20022` и `apps/common/iso20022/{pain001.SCHEMA.name}`; {official}",
            (good, bad))
    ]  # fmt: skip


# --- сборка ------------------------------------------------------------------------------------------


def guarded(title: str, keys: list[str], make: Callable[[], list[Num]]) -> list[Num]:
    """Источник не читается — «нет данных» с причиной, а не упавшая страница и не догадка."""
    try:
        return make()
    except Exception as exc:  # noqa: BLE001 — причина записывается в строку
        why = f"не посчиталось: {type(exc).__name__}: {str(exc)[:160]}"
        return [missing(k, title, why) for k in keys]


def collect(counted: dict[str, Any] | None) -> list[Section]:
    safe_env()
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    with contextlib.suppress(Exception):
        items = load_scenarios()
    total = len(items) if "items" in locals() else 0
    report = full_report(total) if total else None
    rounds = sim_rounds()
    run = corpus_run()
    return [
        Section("Операции и банки", guarded("Операции", ["ops_total"], operations)),
        Section("Деньги и защита",
                guarded("Прогон сценариев", ["run", "attacks", "money"], lambda: safety(total, report))),
        Section("Тесты и сценарии", [
            *guarded("Тесты", ["tests_pytest"], lambda: tests(counted)),
            *guarded("Сценарии", ["scenarios"], lambda: scenarios(load_scenarios())),
            *guarded("Корпус живой речи", ["phrases"], corpus),
        ]),
        Section("Карта покрытия", guarded("Карта покрытия", ["coverage_cells"], coverage)),
        Section("Живая речь на настоящей модели", [
            *guarded("Тренировка", ["sim_last"], lambda: training(rounds)),
            *guarded("Корпус на модели", ["corpus_run"], lambda: corpus_quality(run)),
        ]),
        Section("Второй банк", guarded("Второй банк", ["bank_b_lines"], second_bank)),
        Section("Скорость, память, расход", [
            *guarded("Время ответа", ["speed_sim"], lambda: speed(rounds, run)),
            *guarded("Память сервера", ["memory"], memory),
            *guarded("Расход на модель", ["spend"], lambda: spend(rounds)),
        ]),
        Section("Стандарт обмена", guarded("ISO 20022", ["iso"], iso20022)),
    ]  # fmt: skip


def commit() -> str:
    git = shutil.which("git")
    if not git:
        return ""
    text = run_text([git, "rev-parse", "--short", "HEAD"], ROOT, 20)
    return (text or "").strip()


def cell(text: str) -> str:
    return re.sub(r"\s*\n\s*", " ", text).replace("|", "\\|")


def page(sections: list[Section], at: str | None = None, head: str = "") -> str:
    at = at or datetime.now(MINSK).strftime("%d.%m.%Y %H:%M")
    lost = [row for s in sections for row in s.rows if row.value == NO_DATA]
    lines = [
        "# Числа проекта",
        "",
        f"> Собрано {at}{f', фиксация `{head}`' if head else ''}. Пишет `py scripts/numbers.py`, руками не правится.",
        "> У каждого числа записано, откуда оно. «Нет данных» — источника нет; число не придумано.",
        "",
    ]
    for section in sections:
        lines += [f"## {section.title}", "", "| Что | Число | Откуда |", "|---|---|---|"]
        lines += [f"| {cell(r.title)} | {cell(r.value)} | {cell(r.source)} |" for r in section.rows]
        lines.append("")
    lines += [
        "## Как обновить",
        "",
        "- Все числа: `py scripts/numbers.py` (около минуты, считает и тесты).",
        "- Свежий полный прогон сценариев на правилах: `py scripts/numbers.py --scenarios` (несколько минут).",
        f"- Без данных осталось строк: {len(lost)}" + (f" — {', '.join(r.title for r in lost)}." if lost else "."),
        "",
    ]
    return "\n".join(lines)


def run_scenarios() -> int:
    """Полный прогон сценариев на правилах: отчёт — в `.cache/numbers`, общие отчёты не трогаются."""
    cmd = [find_python(), str(ROOT / "evals" / "run.py"), "--provider", "stub", "--bank", "a",
           "--report-dir", str(SCENARIOS_DIR)]  # fmt: skip
    print("Прогоняю все сценарии на правилах…", flush=True)
    done = subprocess.run(cmd, cwd=ROOT, env=child_env(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)  # fmt: skip
    tail = [x for x in done.stdout.splitlines() if x.strip()][-1:]
    print(*(tail or ["раннер ничего не ответил"]))
    return done.returncode


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = list(sys.argv[1:] if argv is None else argv)
    python = find_python()
    if Path(python).resolve() != Path(sys.executable).resolve() and "HW_NUMBERS_CHILD" not in os.environ:
        launcher = Path(__file__).with_name("numbers.py")
        return subprocess.call([python, str(launcher), *args], cwd=ROOT, env={**child_env(), "HW_NUMBERS_CHILD": "1"})
    p = argparse.ArgumentParser(description="Числа проекта → work/NUMBERS.md")
    p.add_argument("--fast", action="store_true", help="не считать тесты заново")
    p.add_argument("--scenarios", action="store_true", help="сначала прогнать все сценарии на правилах")
    p.add_argument("--print", dest="show", action="store_true", help="только показать, файл не писать")
    p.add_argument("--out", type=Path, default=OUT_FILE)
    opts = p.parse_args(args)
    if opts.scenarios:
        run_scenarios()
    counted = load_json(TESTS_CACHE) if opts.fast else count_tests()
    sections = collect(counted)
    text = page(sections, head=commit())
    if opts.show:
        print(text)
        return 0
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    opts.out.write_text(text, encoding="utf-8", newline="\n")
    rows = [r for s in sections for r in s.rows]
    lost = [r for r in rows if r.value == NO_DATA]
    print(f"{rel(opts.out)}: чисел {len(rows) - len(lost)}, «нет данных» — {len(lost)}")
    for row in lost:
        print(f"  нет данных: {row.title} — {row.source}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
