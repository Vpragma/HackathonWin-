"""Архив проекта для переноса на сервер: закоммиченное состояние и собранный интерфейс, без ключей и данных.

    py scripts/pack.py              # → .cache/release/hackathonwin-<дата>.zip
    py scripts/pack.py --no-build   # не пересобирать интерфейс, взять готовый apps/web/dist

Что внутри: файлы из git на последнем коммите (git archive HEAD) и apps/web/dist. Чего нет и быть не может:
.env, .venv, node_modules, data, logs. После сборки архив проверяется на ключи — найдено что-то похожее, архив
удаляется и печатается, где искать. Последняя строка — PACK=OK или PACK=FAIL.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check  # noqa: E402
import dev  # noqa: E402
import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
OUT_DIR = ROOT / ".cache" / "release"
NEVER = (".env", ".venv/", "node_modules/", "data/", "logs/", ".cache/", ".git/")
TEXT_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".json", ".md", ".txt", ".html", ".css", ".toml", ".yaml", ".yml",
                 ".bat", ".sample", ".map", ".svg", ".cfg", ".ini"}  # fmt: skip


def forbidden(name: str) -> bool:
    parts = name.split("/")
    if parts[-1] == ".env" or (parts[-1].startswith(".env.") and parts[-1] != ".env.sample"):
        return True
    return any(name.startswith(p) or f"/{p}" in f"/{name}" for p in NEVER if p.endswith("/"))


def leaks(archive: Path) -> list[str]:
    found = []
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if forbidden(info.filename):
                found.append(f"{info.filename}: такого файла в архиве быть не должно")
                continue
            if Path(info.filename).suffix.lower() not in TEXT_SUFFIXES:
                continue
            text = zf.read(info).decode("utf-8", errors="ignore")
            for label, rx in check.SECRET_PATTERNS:
                if rx.search(text):
                    found.append(f"{info.filename}: похоже на {label} (значение не показываю)")
    return found


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Архив проекта для сервера")
    parser.add_argument("--no-build", action="store_true", help="не пересобирать интерфейс")
    parser.add_argument("--out", type=Path, default=None, help="куда положить архив")
    args = parser.parse_args(argv)

    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        print("Нужен git и репозиторий проекта: архив собирается из последнего коммита.")
        print("PACK=FAIL")
        return 1
    if not args.no_build:
        ok, note = dev.ensure_build(hw.base_env())
        print(f"Интерфейс: {note}")
        if not ok:
            print("PACK=FAIL")
            return 1
    dist = ROOT / "apps" / "web" / "dist"
    if not (dist / "index.html").is_file():
        print("Нет собранного интерфейса apps/web/dist — запустите без --no-build.")
        print("PACK=FAIL")
        return 1

    stamp = datetime.now(timezone(timedelta(hours=3))).strftime("%Y%m%d-%H%M")
    out = args.out or OUT_DIR / f"hackathonwin-{stamp}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    res = hw.run_capture([git, "-c", "safe.directory=*", "archive", "--format=zip", "-o", str(out), "HEAD"],
                         timeout=300)  # fmt: skip
    if res.code != 0:
        print(f"git archive не сработал:\n{hw.tail(res.output, 10)}")
        print("PACK=FAIL")
        return 1
    added = 0
    with zipfile.ZipFile(out, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(dist.rglob("*")):
            if f.is_file():
                zf.write(f, f.relative_to(ROOT).as_posix())
                added += 1
    problems = leaks(out)
    if problems:
        out.unlink()
        print("В архив попало лишнее — архив удалён:")
        for p in problems[:20]:
            print(f"  {p}")
        print("PACK=FAIL")
        return 1
    size_mb = out.stat().st_size / 1_000_000
    print(f"Архив: {hw.rel(out)} ({size_mb:.1f} МБ; сборка интерфейса — файлов: {added})")
    print("Дальше — docs/09-deploy.md, раздел «Публикация»: загрузить архив на сервер и распаковать.")
    print("PACK=OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
