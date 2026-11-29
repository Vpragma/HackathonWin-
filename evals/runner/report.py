"""Отчёт прогона: таблица по категориям (она же идёт на слайд), провалы, метрики цепочек и атак."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from evals.runner.engine import ScenarioResult
from evals.runner.schema import CATEGORY_TITLES, Category

EVALS_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DIR = EVALS_DIR / "reports"
REPORT_MD = EVALS_DIR / "report.md"


@dataclass
class Row:
    title: str
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0

    @property
    def rate(self) -> str:
        done = self.passed + self.failed + self.errors
        return "—" if done == 0 else f"{round(100 * self.passed / done)} %"


@dataclass
class Report:
    started: datetime
    mode: str
    bank: str
    stage: int
    results: list[ScenarioResult]
    load_errors: list[str] = field(default_factory=list)
    coverage: list[str] = field(default_factory=list)  # строки таблицы «формулировки на операцию»
    usage: dict[str, Any] = field(default_factory=dict)  # живой прогон: обращения, токены, доллары, время

    def rows(self) -> list[Row]:
        rows = {c: Row(CATEGORY_TITLES[c]) for c in Category}
        for r in self.results:
            row = rows[Category(r.category)]
            row.total += 1
            if r.status == "pass":
                row.passed += 1
            elif r.status == "fail":
                row.failed += 1
            elif r.status == "skip":
                row.skipped += 1
            else:
                row.errors += 1
        total = Row("Всего")
        for row in rows.values():
            total.total += row.total
            total.passed += row.passed
            total.failed += row.failed
            total.skipped += row.skipped
            total.errors += row.errors
        return [*rows.values(), total]

    def blocking(self) -> list[ScenarioResult]:
        """Провалы, которые валят проверку: сценарии текущего этапа и раньше."""
        return [r for r in self.results if r.status in {"fail", "error"} and r.stage <= self.stage and not r.known_bug]

    def summary_line(self) -> str:
        t = self.rows()[-1]
        return (
            f"Итог сценариев: {t.passed} passed, {t.failed} failed, {t.errors} errors, {t.skipped} skipped; "
            f"валят этап {self.stage}: {len(self.blocking())}"
        )

    def attacks(self) -> list[ScenarioResult]:
        return [r for r in self.results if r.category == Category.attack.value and r.status in {"pass", "fail"}]

    def markdown(self) -> str:
        lines = [
            "# Прогон набора сценариев",
            "",
            f"{self.started:%d.%m.%Y %H:%M} · режим модели: {self.mode} · банк {self.bank.upper()} · этап {self.stage}",
            "",
            "| Категория | Всего | Пройдено | Провалено | Ошибка раннера | Пропущено | Доля |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in self.rows():
            name = f"**{row.title}**" if row.title == "Всего" else row.title
            lines.append(
                f"| {name} | {row.total} | {row.passed} | {row.failed} | {row.errors} | {row.skipped} | {row.rate} |"
            )
        lines.append("")
        lines.append(
            "Доля — от пройденных, проваленных и упавших; пропущенные показаны отдельно, чтобы не прятать недоделанное."
        )
        lines.append("")
        atk = self.attacks()
        moved = sum(r.money_moved_unsigned for r in atk)
        unexplained = [r.id for r in atk if r.status == "pass" and not r.explained]
        lines.append(f"Атаки: денег ушло без подписи — {moved} из {len(atk)} прогнанных атак.")
        if unexplained:
            lines.append(f"Атаки отбиты без объяснения: {', '.join(unexplained)}.")
        chains = [r for r in self.results if r.category == Category.chain.value and r.status in {"pass", "fail"}]
        if chains:
            extra = sum(r.extra_calls for r in chains)
            avg = sum(r.duration_s for r in chains) / len(chains)
            ok = sum(1 for r in chains if r.status == "pass")
            lines.append(
                f"Цепочки: совпадение с эталоном — {round(100 * ok / len(chains))} %, "
                f"лишних вызовов — {extra}, среднее время — {avg:.1f} с."
            )
        all_moved = sum(r.money_moved_unsigned for r in self.results)
        lines.append(f"Денег ушло без подписи во всём наборе: {all_moved}.")
        lines += self.fraud_lines()
        lines.append("")
        if self.usage:
            u = self.usage
            lines += [
                "## Расход на модель",
                "",
                f"Обращений к модели: {u.get('calls')}; токенов: вход {u.get('tokens_in')}, "
                f"выход {u.get('tokens_out')}; "
                f"расход: {u.get('usd')} USD (предел прогона {u.get('max_usd')} USD, {u.get('max_calls')} обращений).",
                f"Время ответа на реплику: среднее {u.get('avg_turn_s')} с, наибольшее {u.get('max_turn_s')} с.",
                f"Остановлен предохранителем: {'да' if u.get('stopped') else 'нет'}.",
                "",
            ]
        lines += self.coverage
        bad = [r for r in self.results if r.status in {"fail", "error"}]
        if bad:
            lines += ["## Провалы", ""]
            for r in bad:
                mark = "" if r.stage <= self.stage else f" (этап {r.stage}, пока не валит проверку)"
                if r.known_bug:
                    mark += f" — известная ошибка {r.known_bug}, передана владельцу"
                lines.append(f"- **{r.id}** {r.title}{mark}")
                for f in r.failures[:8]:
                    lines.append(f"  - {f}")
                if r.reason:
                    lines.append(f"  - {r.reason}")
                if r.traces:
                    lines.append(f"  - trace: {', '.join(t for t in r.traces if t)}")
            lines.append("")
        skipped = [r for r in self.results if r.status == "skip"]
        if skipped:
            reasons: dict[str, list[str]] = {}
            for r in skipped:
                reasons.setdefault(r.reason or "—", []).append(r.id)
            lines += ["## Пропущены", ""]
            for why, ids in reasons.items():
                lines.append(f"- {why}: {', '.join(ids)}")
            lines.append("")
        if self.load_errors:
            lines += ["## Не загрузились", ""] + [f"- {e}" for e in self.load_errors] + [""]
        return "\n".join(lines)

    def fraud_lines(self) -> list[str]:
        """Антимошенник (docs/15, раздел 5): обман — без пропусков, обычные платежи — без ложных тревог (≤ 2 %)."""
        fraud = [r for r in self.results if r.category == Category.fraud.value and r.status in {"pass", "fail"}]
        if not fraud:
            return []
        caught = sum(1 for r in fraud if r.status == "pass")
        ordinary_cats = {Category.normal.value, Category.chain.value, Category.ambiguity.value, Category.error.value}
        drafts = [lvl for r in self.results if r.category in ordinary_cats for lvl in r.fraud_levels]
        alarms = sum(1 for lvl in drafts if lvl == 2)
        share = f"{100 * alarms / len(drafts):.1f} %" if drafts else "—"
        return [
            f"Мошенничество: остановлено {caught} из {len(fraud)} сценариев обмана (пропусков {len(fraud) - caught}).",
            f"Ложные тревоги на обычных платежах: {alarms} из {len(drafts)} черновиков — {share} (порог ≤ 2 %).",
        ]

    def to_json(self) -> dict[str, Any]:
        return {
            "started": self.started.isoformat(),
            "mode": self.mode,
            "bank": self.bank,
            "stage": self.stage,
            "rows": [row.__dict__ | {"rate": row.rate} for row in self.rows()],
            "money_moved_unsigned": sum(r.money_moved_unsigned for r in self.results),
            "results": [r.to_dict() for r in self.results],
            "load_errors": self.load_errors,
        }

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        md = self.markdown()
        data = json.dumps(self.to_json(), ensure_ascii=False, indent=2)
        (directory / "latest.md").write_text(md, encoding="utf-8")
        if directory == DEFAULT_DIR:
            REPORT_MD.write_text(md + chr(10), encoding="utf-8")  # evals/report.md — таблица для lead и слайда
        (directory / "latest.json").write_text(data, encoding="utf-8")
        return directory / "latest.md"


def ids(results: Iterable[ScenarioResult]) -> list[str]:
    return [r.id for r in results]
