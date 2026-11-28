"""Часы и сигналы для режима одного чата (роль solo).

Работает на системном Python, без зависимостей. Настройки — work/solo.json.

    py scripts/solo.py status   # главное: сколько осталось, можно ли менять код, есть ли новое от человека
    py scripts/solo.py ack      # «пожелания человека из work/HUMAN.md прочитал»
    py scripts/solo.py wait     # тихо подождать до срока (не дольше 9 минут) и показать status

Строки, по которым принимаются решения:
    SOLO=RUN | SOLO=STOP      — работать дальше или всё, срок вышел (или человек положил work/STOP)
    PHASE=WORK | PHASE=FINISH — обычная работа или финиш: нового не начинать, довести до сдачи
    CODE=WAIT | CODE=GO       — команда ещё передаёт дела (только читать) или файлы можно менять
    HUMAN=NEW | HUMAN=NONE    — в work/HUMAN.md есть непрочитанное или нет
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "work" / "solo.json"
STOP_FILE = ROOT / "work" / "STOP"
HUMAN_FILE = ROOT / "work" / "HUMAN.md"
HANDOVER_DIR = ROOT / "work" / "handover"
ACK_FILE = ROOT / "data" / "solo" / "human-ack.txt"

TEAM = [
    "lead",
    "dev-agent",
    "dev-bank",
    "dev-web",
    "designer",
    "tester",
    "security-tester",
    "auditor",
    "editor",
    "devops",
]
FINISH_MINUTES = 45
MAX_WAIT_SECONDS = 540

DEFAULTS = {
    "deadline": "2026-11-29T12:30:00+03:00",
    "handover_started": "2026-11-28T23:00:00+03:00",
    "handover_minutes": 20,
}


def load_config() -> dict:
    config = dict(DEFAULTS)
    try:
        config.update(json.loads(CONFIG.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError):
        pass
    return config


def parse_time(value: str, fallback: str) -> datetime:
    for raw in (value, fallback):
        try:
            moment = datetime.fromisoformat(str(raw))
        except ValueError:
            continue
        if moment.tzinfo is not None:
            return moment
    return datetime.now(UTC)


def fmt(moment: datetime) -> str:
    return moment.strftime("%d.%m.%Y %H:%M")


def fmt_left(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    return f"{minutes // 60} ч {minutes % 60:02d} мин"


def human_mtime() -> int:
    try:
        return int(HUMAN_FILE.stat().st_mtime)
    except OSError:
        return 0


def acked_mtime() -> int:
    try:
        return int(ACK_FILE.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def handed_over() -> list[str]:
    return [role for role in TEAM if (HANDOVER_DIR / f"{role}.md").is_file()]


def seconds_left(config: dict) -> float:
    deadline = parse_time(config["deadline"], DEFAULTS["deadline"])
    return (deadline - datetime.now(UTC)).total_seconds()


def cmd_status() -> int:
    config = load_config()
    deadline = parse_time(config["deadline"], DEFAULTS["deadline"])
    now = datetime.now(UTC).astimezone(deadline.tzinfo)
    left = deadline - now
    stop_by_file = STOP_FILE.exists()
    stopped = stop_by_file or left.total_seconds() <= 0

    print("SOLO=%s" % ("STOP" if stopped else "RUN"))
    if stop_by_file:
        print("Человек положил файл work/STOP: работа остановлена. Ничего больше не меняй.")
    print(f"Сейчас: {fmt(now)} · работаем до: {fmt(deadline)} · осталось: {fmt_left(left)}")
    if stopped:
        if not stop_by_file:
            print("Срок вышел. Новую работу не начинай. Не дописан work/STATUS.md — допиши и остановись.")
        return 0

    if left <= timedelta(minutes=FINISH_MINUTES):
        print("PHASE=FINISH — нового не начинай: зелёная проверка, сохранить, переписать work/STATUS.md для человека.")
    else:
        print("PHASE=WORK")

    started = parse_time(config["handover_started"], DEFAULTS["handover_started"])
    wait_until = started + timedelta(minutes=int(config.get("handover_minutes", 20)))
    done = handed_over()
    missing = [role for role in TEAM if role not in done]
    if not missing or now >= wait_until:
        note = "все записки на месте" if not missing else "срок передачи вышел; без записки: " + ", ".join(missing)
        print(f"CODE=GO — файлы можно менять ({note}).")
    else:
        print(
            f"CODE=WAIT — команда передаёт дела: записок {len(done)} из {len(TEAM)}, ждём: {', '.join(missing)}. "
            f"До {wait_until.strftime('%H:%M')} только читай, файлы проекта не меняй."
        )

    changed = human_mtime()
    if changed and changed != acked_mtime():
        when = datetime.fromtimestamp(changed, tz=deadline.tzinfo).strftime("%d.%m %H:%M")
        print(f"HUMAN=NEW — work/HUMAN.md изменён {when}: прочитай, учти и выполни py scripts/solo.py ack")
    else:
        print("HUMAN=NONE")
    return 0


def cmd_ack() -> int:
    ACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACK_FILE.write_text(str(human_mtime()), encoding="utf-8")
    print("Отмечено: пожелания из work/HUMAN.md прочитаны.")
    return 0


def cmd_wait() -> int:
    pause = min(MAX_WAIT_SECONDS, max(0.0, seconds_left(load_config())))
    end = time.monotonic() + pause
    while time.monotonic() < end and not STOP_FILE.exists():
        time.sleep(min(5.0, max(0.1, end - time.monotonic())))
    return cmd_status()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Часы и сигналы режима одного чата")
    parser.add_argument("command", nargs="?", default="status", choices=["status", "ack", "wait"])
    args = parser.parse_args(argv)
    if args.command == "ack":
        return cmd_ack()
    if args.command == "wait":
        return cmd_wait()
    return cmd_status()


if __name__ == "__main__":
    sys.exit(main())
