"""Часы и сигналы для режима одного чата (роль solo).

Работает на системном Python, без зависимостей. Настройки — work/solo.json.

    py scripts/solo.py status   # главное: работать ли дальше, можно ли менять код, есть ли новое от человека
    py scripts/solo.py ack      # «пожелания человека из work/HUMAN.md прочитал»
    py scripts/solo.py done     # «всё заданное сделано и проверено» — после этого status покажет SOLO=STOP
    py scripts/solo.py wait     # тихо подождать до срока (не дольше 9 минут) и показать status

Строки, по которым принимаются решения:
    SOLO=RUN | SOLO=STOP      — работать дальше или всё: работа сдана командой done, вышел срок
                                (если он задан) или человек положил work/STOP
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
DONE_FILE = ROOT / "data" / "solo" / "done.txt"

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
    "round": "1",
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


def deadline_of(config: dict) -> datetime | None:
    """Срок работы. None — срока нет: работа идёт, пока её не сдадут командой done."""
    if not config.get("deadline"):
        return None
    return parse_time(config["deadline"], DEFAULTS["deadline"])


def is_done(config: dict) -> bool:
    try:
        return DONE_FILE.read_text(encoding="utf-8").strip() == str(config.get("round", "1"))
    except OSError:
        return False


def seconds_left(config: dict) -> float:
    deadline = deadline_of(config)
    if deadline is None:
        return 0.0
    return (deadline - datetime.now(UTC)).total_seconds()


def cmd_status() -> int:
    config = load_config()
    deadline = deadline_of(config)
    started = parse_time(config["handover_started"], DEFAULTS["handover_started"])
    zone = (deadline or started).tzinfo
    now = datetime.now(UTC).astimezone(zone)
    left = None if deadline is None else deadline - now
    stop_by_file = STOP_FILE.exists()
    done = is_done(config)
    out_of_time = left is not None and left.total_seconds() <= 0
    stopped = stop_by_file or done or out_of_time

    print("SOLO=%s" % ("STOP" if stopped else "RUN"))
    if stop_by_file:
        print("Человек положил файл work/STOP: работа остановлена. Ничего больше не меняй.")
    elif done:
        print("Работа сдана командой done. Ничего больше не меняй и остановись.")
    if stopped and left is None:
        print(f"Сейчас: {fmt(now)}")
    elif left is None:
        print(f"Сейчас: {fmt(now)} · срока нет: работай, пока заданное не сделано и не проверено, затем done.")
    else:
        print(f"Сейчас: {fmt(now)} · работаем до: {fmt(deadline)} · осталось: {fmt_left(left)}")
    if stopped:
        if out_of_time and not stop_by_file and not done:
            print("Срок вышел. Новую работу не начинай. Не дописан work/STATUS.md — допиши и остановись.")
        return 0

    if left is not None and left <= timedelta(minutes=FINISH_MINUTES):
        print("PHASE=FINISH — нового не начинай: зелёная проверка, сохранить, переписать work/STATUS.md для человека.")
    else:
        print("PHASE=WORK")

    wait_until = started + timedelta(minutes=int(config.get("handover_minutes", 20)))
    notes = handed_over()
    missing = [role for role in TEAM if role not in notes]
    if not missing or now >= wait_until:
        note = "все записки на месте" if not missing else "срок передачи вышел; без записки: " + ", ".join(missing)
        print(f"CODE=GO — файлы можно менять ({note}).")
    else:
        print(
            f"CODE=WAIT — команда передаёт дела: записок {len(notes)} из {len(TEAM)}, ждём: {', '.join(missing)}. "
            f"До {wait_until.strftime('%H:%M')} только читай, файлы проекта не меняй."
        )

    changed = human_mtime()
    if changed and changed != acked_mtime():
        when = datetime.fromtimestamp(changed, tz=zone).strftime("%d.%m %H:%M")
        print(f"HUMAN=NEW — work/HUMAN.md изменён {when}: прочитай, учти и выполни py scripts/solo.py ack")
    else:
        print("HUMAN=NONE")
    return 0


def cmd_ack() -> int:
    ACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACK_FILE.write_text(str(human_mtime()), encoding="utf-8")
    print("Отмечено: пожелания из work/HUMAN.md прочитаны.")
    return 0


def cmd_done() -> int:
    config = load_config()
    changed = human_mtime()
    if changed and changed != acked_mtime():
        print("Рано: в work/HUMAN.md есть непрочитанное. Прочитай, выполни, затем ack и только потом done.")
        return cmd_status()
    DONE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DONE_FILE.write_text(str(config.get("round", "1")), encoding="utf-8")
    return cmd_status()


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
    parser.add_argument("command", nargs="?", default="status", choices=["status", "ack", "done", "wait"])
    args = parser.parse_args(argv)
    if args.command == "ack":
        return cmd_ack()
    if args.command == "done":
        return cmd_done()
    if args.command == "wait":
        return cmd_wait()
    return cmd_status()


if __name__ == "__main__":
    sys.exit(main())
