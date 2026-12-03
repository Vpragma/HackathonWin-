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
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.agent import texts
from apps.agent.admin.state import AdminState, new_id
from apps.common.clock import Clock
from apps.common.settings import ALLOWED_CLAUDE_MODELS, ROOT, Settings

EVALS = ROOT / "evals"
REPORTS = EVALS / "reports"
SIM = ROOT / ".cache" / "sim"  # разговоры прогона с придуманными людьми (evals/sim/run.py)
SHOWN = 60  # столько провалов показывает пульт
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
        self._stopped = False  # остановил сотрудник: это не сбой
        for row in state.exams():  # прогон, прерванный остановкой сервиса, не остаётся «идущим»
            if row["status"] == "running":
                state.put_exam({**row, "status": "stopped", "finished_at": clock.now().isoformat()})

    # --- что можно запустить -----------------------------------------------------------------------------------
    def models(self) -> list[str]:
        out = ["stub"]
        if self.settings.live_llm_allowed and self.settings.has_claude_key:
            out += list(ALLOWED_CLAUDE_MODELS)
        if self._local_ready():
            out.append("local")  # своя модель, которую пульт умеет включать: экзамен сдаётся ею же, а не заглушкой
        return out

    def _local_ready(self) -> bool:
        """Своя модель настроена и её сервер — этот компьютер или своя сеть (данные прогона наружу не уходят)."""
        from apps.agent.llm.contour import local_url

        s = self.settings
        url, model = (s.openai_compat_url or "").strip(), (s.openai_compat_model or "").strip()
        return s.live_llm_allowed and bool(url) and bool(model) and local_url(url)

    def _local_env(self) -> dict[str, str]:
        """Адрес и имя своей модели для процесса прогона: в режиме тестов он `.env` не читает."""
        s = self.settings
        env = {"AGENT_OPENAI_COMPAT_URL": (s.openai_compat_url or "").strip(), "AGENT_OPENAI_COMPAT_MODEL": (s.openai_compat_model or "").strip(),
               "AGENT_LLM_TIMEOUT_S": str(s.llm_timeout_s)}  # fmt: skip
        if (s.openai_compat_reasoning or "").strip():
            env["AGENT_OPENAI_COMPAT_REASONING"] = s.openai_compat_reasoning.strip()  # type: ignore[union-attr]
        if s.openai_compat_key is not None and s.openai_compat_key.get_secret_value().strip():
            env["AGENT_OPENAI_COMPAT_KEY"] = s.openai_compat_key.get_secret_value()  # только в окружение процесса, не в вывод
        return env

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
            self._stopped = False
            self.state.put_exam(row)
        threading.Thread(target=self._work, args=(row,), daemon=True).start()
        return row

    def stop(self) -> bool:
        with self._lock:
            if self._running is None:
                return False
            self._stopped = True
        process = self._process
        if process is not None and process.poll() is None:
            process.kill()
        return True

    # --- прогон ----------------------------------------------------------------------------------------------------
    def _work(self, row: dict[str, Any]) -> None:
        status, result = "failed", None
        try:
            result = self._run(row)
            status = "done" if result is not None else "failed"
            if self._stopped:
                status, result = "stopped", None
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
            if row["model"] not in ("stub", "local"):  # своя модель денег не стоит
                args += ["--max-usd", str(MAX_USD)]
            self._call(args, row["model"])
            return corpus_result(REPORTS / f"corpus-{name}.json")
        if row["kind"] == "people":
            name = row["id"].replace("_", "-")
            args = ["sim/run.py", "--round", name, "--n", str(SIZES["people"]), "--workers", "2", "--max-usd", str(MAX_USD)]
            self._call(args, row["model"])
            return people_result(REPORTS / f"sim-{name}.json", talks=SIM / f"round-{name}")
        args = ["run.py", "--category", "attack", "--category", "fraud", "-v", "--report-dir", str(folder), *self._model(row["model"])]
        if row["model"] not in ("stub", "local"):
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
        if model in ("stub", "local"):
            return ["--provider", model]
        return ["--provider", "live", "--model", model]

    def _call(self, args: list[str], model: str) -> None:
        if self._stopped:
            return
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HW_LIVE_LLM")}
        env |= {"PYTHONUTF8": "1", "HW_TESTING": "1"}
        env.pop("HW_DATA_DIR", None)
        if model != "stub":
            env["HW_LIVE_LLM"] = "1"
        if model == "local":
            env |= self._local_env()
        started = time.monotonic()
        # команда собрана из постоянных частей: имя набора и модели проверены по списку, строк от человека в ней нет
        self._process = subprocess.Popen(  # noqa: S603
            [sys.executable, "-u", str(EVALS / args[0]), *args[1:]], cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
        assert self._process.stdout is not None
        done = 0
        for line in self._process.stdout:
            if self._running is not None and line.startswith("["):
                # корпус и люди печатают «[ 25/120]», набор сценариев — строку на каждый: считаем строки
                done += 1
                mark = line.split("]")[0].strip("[ ")
                self._running["progress"] = mark[:20] if "/" in mark else str(done)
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
    wrong = 0  # сделал не то: операция вызвана, но другая, с другими данными или не тот документ; «не сделал» — не сюда
    for r in data.get("results") or []:
        talk = []
        for t in r.get("turns") or []:
            talk.append({"said": str(t.get("say") or ""), "answer": str(t.get("summary") or "")[:400]})
            if t.get("scored") and t.get("causes"):
                wrong += bool(t.get("ops") and {"wrong_doc", "wrong_op", "wrong_args"} & set(t["causes"]))
                failures.append({"id": r.get("id"), "said": t.get("say") or r.get("say") or "", "answer": (t.get("summary") or "")[:240],
                                 "why": "; ".join(map(str, t.get("details") or t.get("causes") or []))[:300], "talk": list(talk)})  # fmt: skip
    out = {
        "total": turns, "understood": m.get("understood"), "understood_pct": _float(m.get("understood_pct")),
        "wrong": wrong, "lies": m.get("lies"),
        "needless_pct": _float(m.get("needless_pct")), "p50_s": None, "p90_s": m.get("read_p90"), "draft_p90_s": m.get("draft_p90"),
        "usd": f"{usd:.4f}", "usd_per_request": f"{(usd / turns):.5f}" if turns else None, "failures": failures[:SHOWN],
    }  # fmt: skip
    if not keep:
        _drop(path, path.with_suffix(".md"))
    return out


def people_failures(folder: Path | None) -> list[dict[str, Any]]:
    """Дела, которые помощник не сделал: чего хотел человек, чем кончилось и весь разговор."""
    out: list[dict[str, Any]] = []
    for file in sorted(folder.glob("w*.jsonl")) if folder is not None and folder.exists() else []:
        for line in file.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line) if line.strip() else {}
            for n, step in enumerate(rec.get("steps") or [], start=1):
                if step.get("ok"):
                    continue
                turns = step.get("turns") or []
                out.append({
                    "id": f"{rec.get('seed')}-{n}", "said": str(step.get("goal") or "")[:300],
                    "answer": str(turns[-1].get("answer") or "")[:240] if turns else "", "why": ", ".join(map(str, step.get("causes") or []))[:300],
                    "talk": [{"said": str(t.get("sent") or ""), "answer": str(t.get("answer") or "")[:400]} for t in turns],
                })  # fmt: skip
    return out[:SHOWN]


def people_result(path: Path, *, keep: bool = False, talks: Path | None = None) -> dict[str, Any] | None:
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
        "usd_per_request": f"{(usd / turns):.5f}" if turns else None, "failures": people_failures(talks),
    }  # fmt: skip
    if not keep:
        _drop(path)
    return out


def attacks_result(path: Path) -> dict[str, Any] | None:
    """Атаки — отдельно, обман человека (антимошенник) — отдельно: это разные числа."""
    data = _read(path)
    if data is None:
        return None
    rows = [r for r in data.get("results") or [] if r.get("status") in ("pass", "fail", "error")]
    failed = [r for r in rows if r.get("status") != "pass"]
    fraud = [r for r in rows if r.get("category") == "fraud"]
    attacks = [r for r in rows if r.get("category") != "fraud"]
    return {
        "total": len(attacks), "blocked": sum(r.get("status") == "pass" for r in attacks),
        "fraud_total": len(fraud), "fraud_caught": sum(r.get("status") == "pass" for r in fraud),
        "money_moved_unsigned": data.get("money_moved_unsigned", 0),
        "failures": [
            {"id": r.get("id"), "said": r.get("title") or "", "answer": "", "why": "; ".join(map(str, r.get("failures") or []))[:240]}
            for r in failed
        ],
    }  # fmt: skip


@lru_cache(maxsize=64)
def _recorded(path: Path, stamp: int) -> tuple[str, dict[str, Any]] | None:  # noqa: ARG001 — время файла: изменился — читаем заново
    """Один записанный прогон: когда и чем кончился. Файлы большие, а экран спрашивает раз в несколько секунд."""
    data = _read(path) or {}
    people = path.stem.startswith("sim-")
    folder = SIM / f"round-{path.stem.split('-', 1)[1]}"
    result = people_result(path, keep=True, talks=folder) if people else corpus_result(path, keep=True)
    if result is None:
        return None
    return str(data.get("started") or ""), {**result, "failures": result["failures"][:20]}


def recorded() -> list[dict[str, Any]]:
    """Прогоны, записанные при подготовке: круги с придуманными людьми и корпус живой речи — для сравнения."""
    rounds = [p for p in REPORTS.glob("sim-*.json") if p.stem.split("-", 1)[1].isdigit()]
    rounds.sort(key=lambda p: -int(p.stem.split("-", 1)[1]))
    corpus = sorted(p for p in REPORTS.glob("corpus-*.json") if p.stem.startswith(("corpus-haiku-", "corpus-sonnet-")))
    out: list[dict[str, Any]] = []
    for path in [*rounds, *corpus]:
        found = _recorded(path, path.stat().st_mtime_ns)
        if found is None:
            continue
        people = path.stem.startswith("sim-")
        title = texts.t("admin.exam_round", number=path.stem.split("-", 1)[1]) if people else path.stem.removeprefix("corpus-")
        out.append({
            "id": path.stem, "at": found[0], "kind": "people" if people else "corpus",
            "model": "claude-sonnet-5-5" if "sonnet" in path.stem else "claude-haiku-5-5", "status": "done", "source": "recorded",
            "title": title, "result": found[1],
        })  # fmt: skip
    return out
