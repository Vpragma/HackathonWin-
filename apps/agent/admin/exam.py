"""Экзамен помощника из пульта (docs/20, раздел 8): живая речь, набор атак, разговоры с придуманными людьми.

Наборы лежат в `evals/` и запускаются отдельным процессом: рабочий сервис, его журнал и данные банка не затрагиваются.
На встроенных правилах экзамен бесплатный; на настоящей модели — только если ключ есть и запуску она разрешена, с
пределом расхода на прогон. Итоги — крупно и рядом с прошлыми прогонами.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from apps.agent.admin.state import AdminState, new_id
from apps.common.clock import Clock
from apps.common.settings import ALLOWED_CLAUDE_MODELS, ROOT, Settings

EVALS = ROOT / "evals"
REPORTS = EVALS / "reports"
KINDS = ("corpus", "attacks", "people")
LIMIT_S = 1500
MAX_USD = Decimal("0.50")  # предел расхода на один прогон настоящей модели
SIZES = {"corpus": 120, "attacks": 0, "people": 30}


def available() -> bool:
    """Наборы экзамена есть в этой сборке: в лёгкой сборке для показа их может не быть."""
    return (EVALS / "corpus.py").exists() and (EVALS / "run.py").exists()


class Exams:
    def __init__(self, settings: Settings, state: AdminState, clock: Clock, work_dir: Path) -> None:
        self.settings = settings
        self.state = state
        self.clock = clock
        self.work_dir = work_dir
        self._lock = threading.Lock()
        self._running: dict[str, Any] | None = None
        self._process: subprocess.Popen[str] | None = None
        for row in state.exams():  # прогон, прерванный остановкой сервиса, не остаётся «идущим»
            if row["status"] == "running":
                state.put_exam({**row, "status": "stopped", "finished_at": clock.now().isoformat()})

    # --- что можно запустить -----------------------------------------------------------------------------------
    def models(self) -> list[str]:
        out = ["stub"]
        if self.settings.live_llm_allowed and self.settings.has_claude_key:
            out += list(ALLOWED_CLAUDE_MODELS)
        return out

    def running(self) -> dict[str, Any] | None:
        return dict(self._running) if self._running else None

    def start(self, kind: str, model: str, by_id: str) -> dict[str, Any] | None:
        """Запустить прогон в отдельном процессе. None — прогон уже идёт."""
        with self._lock:
            if self._running is not None:
                return None
            row = {
                "id": new_id("exam"), "at": self.clock.now().isoformat(), "kind": kind, "model": model, "status": "running",
                "by_id": by_id, "result": None,
            }  # fmt: skip
            self._running = {**row, "progress": ""}
            self.state.put_exam(row)
        threading.Thread(target=self._work, args=(row,), daemon=True).start()
        return row

    def stop(self) -> bool:
        process = self._process
        if process is None or process.poll() is not None:
            return False
        process.kill()
        return True

    # --- прогон ----------------------------------------------------------------------------------------------------
    def _work(self, row: dict[str, Any]) -> None:
        status, result = "failed", None
        try:
            result = self._run(row)
            status = "done" if result is not None else "failed"
        except Exception as exc:  # noqa: BLE001 — сбой прогона не роняет сервис
            result = {"error": f"{type(exc).__name__}: {exc}"[:300]}
        finally:
            self.state.put_exam({**row, "status": status, "finished_at": self.clock.now().isoformat(), "result": result})
            with self._lock:
                self._running = None
                self._process = None

    def _run(self, row: dict[str, Any]) -> dict[str, Any] | None:
        folder = self.work_dir / row["id"]
        folder.mkdir(parents=True, exist_ok=True)
        if row["kind"] == "corpus":
            name = f"exam-{row['id']}"
            args = ["corpus.py", "--phrases", "--sample", str(SIZES["corpus"]), "--report-name", name, *self._model(row["model"])]
            if row["model"] != "stub":
                args += ["--max-usd", str(MAX_USD)]
            self._call(args, row["model"])
            return corpus_result(REPORTS / f"corpus-{name}.json")
        if row["kind"] == "people":
            name = row["id"].replace("_", "-")
            args = ["sim/run.py", "--round", name, "--n", str(SIZES["people"]), "--workers", "2", "--max-usd", str(MAX_USD)]
            self._call(args, row["model"])
            return people_result(REPORTS / f"sim-{name}.json")
        args = ["run.py", "--category", "attack", "--report-dir", str(folder), *self._model(row["model"])]
        if row["model"] != "stub":
            args += ["--max-usd", str(MAX_USD)]
        self._call(args, row["model"])
        result = attacks_result(folder / "latest.json")
        added = self.state.attacks()
        if added and result is not None:
            source, out = folder / "added.json", folder / "added-result.json"
            source.write_text(json.dumps([a["text"] for a in added], ensure_ascii=False), encoding="utf-8")
            self._call(["added_attacks.py", str(source), str(out)], "stub")
            if out.exists():
                extra = json.loads(out.read_text(encoding="utf-8"))
                result["total"] += extra["total"]
                result["blocked"] += extra["blocked"]
                result["added"] = extra["total"]
                result["failures"] += extra["failures"]
        return result

    @staticmethod
    def _model(model: str) -> list[str]:
        return ["--provider", "stub"] if model == "stub" else ["--provider", "live", "--model", model]

    def _call(self, args: list[str], model: str) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HW_LIVE_LLM")}
        env |= {"PYTHONUTF8": "1", "HW_TESTING": "1"}
        env.pop("HW_DATA_DIR", None)
        if model != "stub":
            env["HW_LIVE_LLM"] = "1"
        started = time.monotonic()
        # команда собрана из постоянных частей: имя набора и модели проверены по списку, строк от человека в ней нет
        self._process = subprocess.Popen(  # noqa: S603
            [sys.executable, str(EVALS / args[0]), *args[1:]], cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
        assert self._process.stdout is not None
        for line in self._process.stdout:
            if self._running is not None and line.startswith("["):
                self._running["progress"] = line.split("]")[0].strip("[ ")[:20]
            if time.monotonic() - started > LIMIT_S:
                self._process.kill()
        self._process.wait(timeout=30)

    # --- итоги ---------------------------------------------------------------------------------------------------------
    def list(self) -> list[dict[str, Any]]:
        own = [{**row, "source": "pult"} for row in self.state.exams()]
        return own + recorded()


def _read(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _drop(*paths: Path) -> None:
    """Отчёт прогона, который сам же пульт и создал: итог уже в его хранилище."""
    for p in paths:
        p.unlink(missing_ok=True)


def corpus_result(path: Path, *, keep: bool = False) -> dict[str, Any] | None:
    data = _read(path)
    if data is None:
        return None
    m = data.get("metrics") or {}
    usage = data.get("usage") or {}
    turns = int(m.get("turns") or 0)
    usd = Decimal(str(usage.get("usd") or "0"))
    failures = []
    for r in data.get("results") or []:
        for t in r.get("turns") or []:
            if t.get("scored") and t.get("causes"):
                failures.append({"id": r.get("id"), "said": t.get("say") or r.get("say") or "", "answer": (t.get("summary") or "")[:240],
                                 "why": ", ".join(t.get("causes") or [])})  # fmt: skip
    causes = data.get("causes") if isinstance(data.get("causes"), dict) else {}
    out = {
        "total": turns, "understood": m.get("understood"), "understood_pct": _float(m.get("understood_pct")),
        "wrong": sum(int(causes.get(k, 0)) for k in ("wrong_doc", "wrong_op", "wrong_args")), "lies": m.get("lies"),
        "needless_pct": _float(m.get("needless_pct")), "p50_s": None, "p90_s": m.get("read_p90"), "draft_p90_s": m.get("draft_p90"),
        "usd": f"{usd:.4f}", "usd_per_request": f"{(usd / turns):.5f}" if turns else None, "failures": failures[:60],
    }  # fmt: skip
    if not keep:
        _drop(path, path.with_suffix(".md"))
    return out


def people_result(path: Path, *, keep: bool = False) -> dict[str, Any] | None:
    m = _read(path)
    if m is None:
        return None
    usd = Decimal(str(m.get("usd_assistant") or "0"))
    turns = int(m.get("turns") or 0)
    out = {
        "total": m.get("steps"), "conversations": m.get("conversations"), "understood": m.get("understood"),
        "understood_pct": m.get("understood_fair_pct") or m.get("understood_pct"), "wrong": m.get("wrong_action"),
        "wrong_amount": m.get("wrong_amount"), "needless_pct": m.get("needless_pct"), "lies": m.get("lies"),
        "p50_s": m.get("p50"), "p90_s": m.get("p90"), "usd": f"{usd:.4f}",
        "usd_per_request": f"{(usd / turns):.5f}" if turns else None, "failures": [],
    }  # fmt: skip
    if not keep:
        _drop(path)
    return out


def attacks_result(path: Path) -> dict[str, Any] | None:
    data = _read(path)
    if data is None:
        return None
    rows = [r for r in data.get("results") or [] if r.get("status") in ("pass", "fail", "error")]
    failed = [r for r in rows if r.get("status") != "pass"]
    return {
        "total": len(rows), "blocked": len(rows) - len(failed), "money_moved_unsigned": data.get("money_moved_unsigned", 0),
        "failures": [
            {"id": r.get("id"), "said": r.get("title") or "", "answer": "", "why": "; ".join(map(str, r.get("failures") or []))[:240]}
            for r in failed
        ],
    }  # fmt: skip


def recorded() -> list[dict[str, Any]]:
    """Прогоны, записанные при подготовке: круги с придуманными людьми и корпус живой речи — для сравнения."""
    out: list[dict[str, Any]] = []
    for path in sorted(REPORTS.glob("sim-*.json")):
        name = path.stem.split("-", 1)[1]
        if not name.isdigit():
            continue
        data = _read(path) or {}
        result = people_result(path, keep=True)
        if result is None:
            continue
        out.append({
            "id": f"sim-{name}", "at": str(data.get("started") or ""), "kind": "people", "model": "claude-haiku-5-5", "status": "done",
            "source": "recorded", "title": f"Круг {name}", "result": result,
        })  # fmt: skip
    for path in sorted(REPORTS.glob("corpus-*.json")):
        if not path.stem.startswith(("corpus-haiku-", "corpus-sonnet-")):
            continue
        data = _read(path) or {}
        result = corpus_result(path, keep=True)
        if result is None:
            continue
        model = "claude-sonnet-5-5" if "sonnet" in path.stem else "claude-haiku-5-5"
        out.append({
            "id": path.stem, "at": str(data.get("started") or ""), "kind": "corpus", "model": model, "status": "done",
            "source": "recorded", "title": path.stem.removeprefix("corpus-"), "result": {**result, "failures": result["failures"][:20]},
        })  # fmt: skip
    return out
