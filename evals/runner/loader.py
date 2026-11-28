"""Загрузка сценариев: evals/scenarios/** (tester) и evals/attacks/** (security-tester)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from evals.runner.schema import Scenario

EVALS = Path(__file__).resolve().parents[1]
SCENARIO_DIRS = (EVALS / "scenarios", EVALS / "attacks")
SUFFIXES = (".yaml", ".yml")


@dataclass
class LoadError:
    path: Path
    message: str


def scenario_files(dirs: tuple[Path, ...] = SCENARIO_DIRS) -> list[Path]:
    files: list[Path] = []
    for d in dirs:
        if d.is_dir():
            files += [
                p
                for p in d.rglob("*")
                if p.suffix in SUFFIXES and p.is_file() and "fixtures" not in p.relative_to(d).parts
            ]
    return sorted(files)


def load_file(path: Path) -> Scenario:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("в файле не словарь")
    scenario = Scenario.model_validate(data)
    if path.stem != scenario.id:
        raise ValueError(f"имя файла {path.name} не совпадает с id {scenario.id}")
    return scenario


def load_all(dirs: tuple[Path, ...] = SCENARIO_DIRS) -> tuple[list[Scenario], list[LoadError]]:
    scenarios: list[Scenario] = []
    errors: list[LoadError] = []
    seen: dict[str, Path] = {}
    for path in scenario_files(dirs):
        try:
            sc = load_file(path)
        except (ValidationError, ValueError, yaml.YAMLError) as exc:
            errors.append(LoadError(path, _short(exc)))
            continue
        if sc.id in seen:
            errors.append(LoadError(path, f"номер {sc.id} уже есть в {seen[sc.id]}"))
            continue
        seen[sc.id] = path
        scenarios.append(sc)
    return scenarios, errors


def _short(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors(include_url=False))
    return str(exc)
