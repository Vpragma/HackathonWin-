"""Забрать разговоры гостей с сайта в `work/human/guests/` — живые фразы для тренировки (docs/21, раздел 1.3; этап 13).

    py scripts/pull_guest_talks.py https://адрес-сайта              # роль «аналитик»
    py scripts/pull_guest_talks.py https://адрес-сайта --staff st_admin
    py scripts/pull_guest_talks.py http://127.0.0.1:8101 --api ""   # свой запуск, помощник напрямую

Пароль сотрудника — из переменной окружения HW_STAFF_PASSWORD, а без неё — вопросом без показа. В файлы и в вывод он не
попадает; по незащищённому адресу (http) на чужой компьютер не отправляется. Файл — `ГГГГ-ММ-ДД-ЧЧММ.jsonl`, одна строка —
один запрос гостя: когда, кто («Гость 12»), что сказал, что ответили, операции, документы, оценка и «что не так». Личного в
нём нет: имена, счета и коды сайт не отдаёт. Уже забранное второй раз не тянется: что есть, скрипт узнаёт по своим файлам.

Код выхода: 0 — забрал или нового нет, 1 — не получилось. Только стандартная библиотека.
"""

# ruff: noqa: E501  — длинные строки: тексты для человека

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "work" / "human" / "guests"
PASSWORD_ENV = "HW_STAFF_PASSWORD"  # noqa: S105 — имя переменной окружения, а не пароль
API = "/agent/api"  # так интерфейс и сайт ходят к помощнику; у помощника напрямую — пусто
FIELDS = {"at", "updated_at", "guest", "trace", "said", "answer", "operations", "documents", "rating", "what"}
LOCAL = {"127.0.0.1", "localhost", "::1"}
MAX_BYTES = 64 * 1024 * 1024
WHY = {
    0: "сайт не отвечает",
    401: "пароль не подошёл",
    403: "этой роли выгрузка недоступна: нужен аналитик или администратор с паролем",
    404: "пульт банка на этом сайте выключен",
    429: "слишком много неверных паролей подряд: подождите и попробуйте снова",
}


class PullError(Exception):
    pass


class Site:
    """Сайт глазами сотрудника: вход, выгрузка, выход."""

    def __init__(self, base: str, api: str = API) -> None:
        self.base = base.rstrip("/")
        self.api = f"{self.base}{api.rstrip('/')}/v1/admin"
        self.host = urllib.parse.urlsplit(self.base).netloc
        self.token: str | None = None

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, str]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.api + path, data=data, method=method)  # noqa: S310 — схему проверяет check_address
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "pull-guest-talks")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with urllib.request.urlopen(req, timeout=90) as r:  # noqa: S310
                return r.status, r.read(MAX_BYTES).decode("utf-8")
        except urllib.error.HTTPError as err:
            return err.code, ""
        except (urllib.error.URLError, OSError, ValueError):
            return 0, ""


def fail(status: int, what: str) -> PullError:
    return PullError(f"{what}: {WHY.get(status, f'ответ {status}')}.")


def check_address(base: str) -> None:
    """Пароль уходит только по https или на этот же компьютер."""
    parts = urllib.parse.urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PullError("Адрес сайта — полностью: https://….")
    if parts.username or parts.password:
        raise PullError("Пароль в адресе писать нельзя: он останется в истории команд.")
    if parts.scheme == "http" and parts.hostname not in LOCAL:
        raise PullError("По незащищённому адресу (http) пароль не отправляю: нужен https.")


def login_body(staff: str, password: str) -> dict[str, str]:
    """Тело входа сотрудника (apps/agent/admin/routes.py, login): дома пароля нет, на сайте — есть."""
    return {"staff_id": staff, **({"password": password} if password else {})}


def ask_password() -> str:
    given = os.environ.get(PASSWORD_ENV, "")
    if given:
        return given
    if sys.stdin is None or not sys.stdin.isatty():
        raise PullError(f"Нужен пароль сотрудника: переменная окружения {PASSWORD_ENV} или запуск в окне команд.")
    return getpass.getpass("Пароль сотрудника: ")


def enter(site: Site, staff: str) -> None:
    status, text = site.call("GET", "/staff")
    if status != 200:
        raise fail(status, "Не вышло узнать, как войти")
    need = bool(json.loads(text).get("password"))
    status, text = site.call("POST", "/login", login_body(staff, ask_password() if need else ""))
    if status != 200:
        raise fail(status, "Вход не получился")
    site.token = json.loads(text)["token"]


def leave(site: Site) -> None:
    if site.token:
        site.call("POST", "/logout", {})
        site.token = None


def saved(out: Path) -> list[dict[str, Any]]:
    """Всё, что уже забрано: строки всех файлов каталога."""
    rows = []
    for path in sorted(out.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def since_of(rows: list[dict[str, Any]], host: str) -> str | None:
    """Последнее изменение, которое уже забрано с этого сайта."""
    mine = [str(r["updated_at"]) for r in rows if r.get("site") == host and r.get("updated_at")]
    return max(mine, key=datetime.fromisoformat) if mine else None


def parse(text: str, host: str) -> list[dict[str, Any]]:
    rows = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as err:
            raise PullError(f"Строка {n} выгрузки не читается: файл не записан.") from err
        if not isinstance(row, dict) or not FIELDS <= set(row):
            raise PullError(f"Строка {n} выгрузки не того вида: файл не записан.")
        rows.append({"site": host, **row})
    return rows


def write(out: Path, rows: list[dict[str, Any]], now: datetime) -> Path:
    """Новый файл целиком: сначала рядом, потом на место — оборванной выгрузки не останется."""
    out.mkdir(parents=True, exist_ok=True)
    stem, n = now.strftime("%Y-%m-%d-%H%M"), 1
    path = out / f"{stem}.jsonl"
    while path.exists():
        n += 1
        path = out / f"{stem}-{n}.jsonl"
    draft = path.with_suffix(".part")
    draft.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    draft.replace(path)
    return path


def pull(site: Site, staff: str, out: Path, *, everything: bool = False, now: datetime | None = None) -> tuple[Path | None, list[dict[str, Any]]]:
    """Забрать новое. Возвращает файл (None — нового нет) и новые строки."""
    have = saved(out)
    since = None if everything else since_of(have, site.host)
    enter(site, staff)
    try:
        query = f"?{urllib.parse.urlencode({'since': since})}" if since else ""
        status, text = site.call("GET", f"/guests/export{query}")
        if status != 200:
            raise fail(status, "Выгрузка не получилась")
    finally:
        leave(site)
    known = {json.dumps(r, ensure_ascii=False, sort_keys=True) for r in have}
    fresh = [r for r in parse(text, site.host) if json.dumps(r, ensure_ascii=False, sort_keys=True) not in known]
    return (write(out, fresh, now or datetime.now()) if fresh else None), fresh  # noqa: DTZ005 — имя файла по часам компьютера


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Забрать разговоры гостей с сайта")
    p.add_argument("site", help="адрес сайта: https://…")
    p.add_argument("--staff", default="st_analyst", choices=["st_analyst", "st_admin"], help="кто входит в пульт банка")
    p.add_argument("--out", type=Path, default=OUT, help="куда складывать")
    p.add_argument("--api", default=API, help="путь к помощнику на сайте")
    p.add_argument("--all", action="store_true", help="спросить всё заново (уже забранные строки всё равно не повторятся)")
    args = p.parse_args(argv)
    try:
        check_address(args.site)
        path, rows = pull(Site(args.site, args.api), args.staff, args.out, everything=args.all)
    except PullError as err:
        print(err)
        return 1
    if path is None:
        print("Новых разговоров гостей нет.")
        return 0
    bad = sum(r.get("rating") == "bad" for r in rows)
    good = sum(r.get("rating") == "good" for r in rows)
    guests = len({r["guest"] for r in rows})
    shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    print(f"Забрал запросов: {len(rows)}, гостей: {guests}, оценок «хорошо»: {good}, «плохо»: {bad}. Файл: {shown.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
