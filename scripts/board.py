#!/usr/bin/env python3
"""Доска команды: задачи и сообщения между чатами-ролями.

Только стандартная библиотека. Каждое событие — отдельный файл в work/board/events,
поэтому несколько чатов могут писать одновременно и ничего не теряют.
Справка: py scripts/board.py -h   |   правила: work/board/README.md
"""

import argparse
import json
import os
import random
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / "work" / "board"
EVENTS = BOARD / "events"
SEEN = BOARD / "seen"
ALIVE = BOARD / "alive"
SNAPSHOT = BOARD / "BOARD.md"

ROLES = [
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
    "hq",
    "human",
]
WORKERS = [r for r in ROLES if r not in ("hq", "human")]
OPEN_STATES = ("new", "taken", "rejected")
STATE_RU = {
    "new": "ждёт",
    "taken": "в работе",
    "rejected": "вернули",
    "done": "на приёмке",
    "accepted": "принято",
    "cancelled": "снято",
}

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def fail(msg):
    print("ОШИБКА: " + msg)
    sys.exit(2)


def utcnow():
    return datetime.now(UTC)


def check_role(role, allow_all=False):
    if allow_all and role == "all":
        return role
    if role not in ROLES:
        fail("нет роли «%s». Роли: %s%s" % (role, ", ".join(ROLES), ", all" if allow_all else ""))
    return role


def touch_alive(role):
    try:
        ALIVE.mkdir(parents=True, exist_ok=True)
        (ALIVE / role).write_text(utcnow().isoformat(), encoding="utf-8")
    except Exception:
        pass


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".%d.%04x.tmp" % (os.getpid(), random.randrange(16**4)))
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(str(tmp), str(path))
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    os.replace(str(tmp), str(path))


def write_event(ev):
    now = utcnow()
    ev["ts"] = now.isoformat()
    ev["id"] = "%s-%s-%04x" % (now.strftime("%Y%m%dT%H%M%S.%fZ"), ev["from"], random.randrange(16**4))
    write_atomic(EVENTS / (ev["id"] + ".json"), json.dumps(ev, ensure_ascii=False, indent=1))
    touch_alive(ev["from"])
    try:
        render_snapshot()
    except Exception:
        pass
    return ev


def load_events():
    if not EVENTS.exists():
        return []
    out = []
    for name in sorted(os.listdir(str(EVENTS))):
        if not name.endswith(".json"):
            continue
        try:
            ev = json.loads((EVENTS / name).read_text(encoding="utf-8"))
            if isinstance(ev, dict) and "type" in ev and "from" in ev:
                ev.setdefault("id", name[:-5])
                out.append(ev)
        except Exception:
            continue
    return out


def build(events):
    """Возвращает (tasks, project_done, recipients) — состояние доски после всех событий."""
    tasks = {}
    done_flag = False
    rcpt = {}
    for ev in events:
        t = ev.get("type")
        tid = ev.get("task")
        to = set()
        if t == "task" and tid:
            tasks[tid] = {
                "id": tid,
                "title": ev.get("title", ""),
                "body": ev.get("body", ""),
                "ref": ev.get("ref", ""),
                "accept": ev.get("accept", ""),
                "kind": ev.get("kind", "work"),
                "review": list(ev.get("review") or []),
                "creator": ev["from"],
                "assignee": ev.get("to", ""),
                "state": "new",
                "notes": [],
                "created": ev.get("ts", ""),
                "updated": ev.get("ts", ""),
            }
            to.add(ev.get("to", ""))
        elif t in ("take", "done", "accept", "reject", "reassign", "cancel") and tid in tasks:
            task = tasks[tid]
            task["updated"] = ev.get("ts", "")
            if ev.get("note"):
                task["notes"].append((ev["from"], t, ev["note"]))
            if t == "take":
                task["state"] = "taken"
            elif t == "done":
                task["state"] = "done"
                task["commit"] = ev.get("commit", "")
                to.add(task["creator"])
                to.update(task["review"])
            elif t == "accept":
                task["state"] = "accepted"
                to.add(task["assignee"])
                to.add(task["creator"])
            elif t == "reject":
                task["state"] = "rejected"
                to.add(task["assignee"])
            elif t == "reassign":
                to.add(task["assignee"])
                task["assignee"] = ev.get("to", task["assignee"])
                task["state"] = "new"
                to.add(task["assignee"])
            elif t == "cancel":
                task["state"] = "cancelled"
                to.add(task["assignee"])
        elif t == "msg":
            to.add(ev.get("to", "all"))
        elif t == "project_done":
            done_flag = True
            to.add("all")
        elif t == "project_reopen":
            done_flag = False
            to.add("all")
        to.discard(ev["from"])
        to.discard("")
        rcpt[ev["id"]] = to
    return tasks, done_flag, rcpt


def is_for(role, ev, rcpt):
    to = rcpt.get(ev["id"], set())
    return ev["from"] != role and (role in to or "all" in to)


def wakes(role, ev, rcpt):
    """Будит ли событие роль, которая ждёт. Сообщения «всем» будят только от lead, hq и human."""
    if not is_for(role, ev, rcpt):
        return False
    to = rcpt.get(ev["id"], set())
    if role in to:
        return True
    return ev["type"] != "msg" or ev["from"] in ("lead", "hq", "human")


def read_seen(role):
    p = SEEN / (role + ".txt")
    if not p.exists():
        return set()
    try:
        return set(x.strip() for x in p.read_text(encoding="utf-8").splitlines() if x.strip())
    except Exception:
        return set()


def add_seen(role, ids):
    if not ids:
        return
    SEEN.mkdir(parents=True, exist_ok=True)
    with open(str(SEEN / (role + ".txt")), "a", encoding="utf-8") as f:
        for i in ids:
            f.write(i + "\n")


def short(text, n=110):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def describe(ev, tasks):
    t = ev["type"]
    tid = ev.get("task", "")
    task = tasks.get(tid, {})
    title = short(task.get("title", ""), 70)
    who = ev["from"]
    if t == "task":
        line = "[задача %s] от %s: «%s»" % (tid, who, title)
        if task.get("ref"):
            line += " (%s)" % task["ref"]
        if task.get("kind") and task["kind"] != "work":
            line += " [%s]" % task["kind"]
        return line
    if t == "take":
        return "[взял %s] %s: «%s»" % (tid, who, title)
    if t == "done":
        return "[сделано %s] %s: «%s»%s" % (
            tid,
            who,
            title,
            (" — " + short(ev.get("note"), 140)) if ev.get("note") else "",
        )
    if t == "accept":
        return "[принято %s] %s: «%s»%s" % (
            tid,
            who,
            title,
            (" — " + short(ev.get("note"), 140)) if ev.get("note") else "",
        )
    if t == "reject":
        return "[вернули %s] %s: «%s» — %s" % (tid, who, title, short(ev.get("note"), 200))
    if t == "reassign":
        return "[передано %s] %s → %s: «%s»" % (tid, who, ev.get("to", ""), title)
    if t == "cancel":
        return "[снято %s] %s: «%s»" % (tid, who, title)
    if t == "msg":
        return "[сообщение] %s → %s: %s" % (who, ev.get("to", "all"), short(ev.get("body"), 400))
    if t == "project_done":
        return "[ПРОЕКТ ГОТОВ] %s%s" % (who, (": " + short(ev.get("note"), 200)) if ev.get("note") else "")
    if t == "project_reopen":
        return "[проект снова открыт] %s" % who
    return "[%s] %s" % (t, who)


def alive_minutes(role):
    p = ALIVE / role
    if not p.exists():
        return None
    try:
        return max(0, int((time.time() - p.stat().st_mtime) / 60))
    except Exception:
        return None


def role_tasks(tasks, role):
    mine = [t for t in tasks.values() if t["assignee"] == role]
    todo = [t for t in mine if t["state"] in ("new", "rejected")]
    work = [t for t in mine if t["state"] == "taken"]
    wait = [t for t in mine if t["state"] == "done"]
    review = [
        t
        for t in tasks.values()
        if t["state"] == "done" and t["assignee"] != role and (t["creator"] == role or role in t["review"])
    ]
    key = lambda t: t["created"]
    return sorted(todo, key=key), sorted(work, key=key), sorted(wait, key=key), sorted(review, key=key)


def print_inbox(role, events, tasks, done_flag, rcpt, mark=True):
    seen = read_seen(role)
    fresh = [ev for ev in events if ev["id"] not in seen and is_for(role, ev, rcpt)]
    print("== Доска: %s ==  PROJECT=%s" % (role, "DONE" if done_flag else "ACTIVE"))
    if fresh:
        print("Новое (%d):" % len(fresh))
        for ev in fresh[-40:]:
            print("  " + describe(ev, tasks))
    else:
        print("Нового нет.")
    todo, work, wait, review = role_tasks(tasks, role)
    if work:
        print("В работе у тебя: " + "; ".join("%s «%s»" % (t["id"], short(t["title"], 60)) for t in work))
    if todo:
        print(
            "Ждут тебя (%d): " % len(todo)
            + "; ".join(
                "%s%s «%s»" % (t["id"], " (вернули)" if t["state"] == "rejected" else "", short(t["title"], 60))
                for t in todo[:12]
            )
        )
    if wait:
        print("Сдано, ждёт приёмки: " + ", ".join(t["id"] for t in wait[:20]))
    if review:
        print(
            "Тебе на приёмку (%d): " % len(review)
            + "; ".join("%s от %s «%s»" % (t["id"], t["assignee"], short(t["title"], 50)) for t in review[:12])
        )
    if not (work or todo or review):
        print("Задач для тебя сейчас нет. Жди: py scripts/board.py wait --role %s --timeout 540" % role)
    if mark:
        add_seen(role, [ev["id"] for ev in events if ev["id"] not in seen])
    touch_alive(role)


def render_snapshot():
    events = load_events()
    tasks, done_flag, rcpt = build(events)
    local = datetime.now().strftime("%d.%m.%Y %H:%M")
    lines = [
        "# Доска команды",
        "",
        "Этот файл собирается сам из событий в `work/board/events`. Руками его не правят.",
        "",
        "**Обновлено:** %s · **Проект:** %s" % (local, "ГОТОВ" if done_flag else "в работе"),
        "",
        "## Кто чем занят",
        "",
        "| Роль | В работе | Ждут | На приёмке | Принято | Был на связи |",
        "|---|---|---|---|---|---|",
    ]
    for role in WORKERS:
        mine = [t for t in tasks.values() if t["assignee"] == role]
        work = [t for t in mine if t["state"] == "taken"]
        m = alive_minutes(role)
        lines.append(
            "| %s | %s | %d | %d | %d | %s |"
            % (
                role,
                "; ".join("%s %s" % (t["id"], short(t["title"], 40)) for t in work) or "—",
                len([t for t in mine if t["state"] in ("new", "rejected")]),
                len([t for t in mine if t["state"] == "done"]),
                len([t for t in mine if t["state"] == "accepted"]),
                "не выходил" if m is None else ("%d мин назад" % m),
            )
        )
    lines += ["", "## Открытые задачи", ""]
    opened = sorted(
        [t for t in tasks.values() if t["state"] in OPEN_STATES + ("done",)],
        key=lambda t: (t["assignee"], t["created"]),
    )
    if not opened:
        lines.append("Нет.")
    for t in opened:
        lines.append(
            "- `%s` · %s · **%s** · %s%s — от %s"
            % (
                t["id"],
                t["assignee"],
                STATE_RU.get(t["state"], t["state"]),
                short(t["title"], 90),
                (" (%s)" % t["ref"]) if t["ref"] else "",
                t["creator"],
            )
        )
    lines += ["", "## Последние события", ""]
    for ev in events[-25:][::-1]:
        lines.append("- " + describe(ev, tasks))
    write_atomic(SNAPSHOT, "\n".join(lines) + "\n")


def get_text(args):
    if getattr(args, "file", None):
        p = Path(args.file)
        if not p.is_absolute():
            p = ROOT / p
        try:
            return p.read_text(encoding="utf-8").strip()
        except Exception as e:
            fail("не прочитал файл %s: %s" % (args.file, e))
    return (getattr(args, "text", None) or "").strip()


def new_task_id(tasks):
    for _ in range(100):
        tid = "t%04x" % random.randrange(16**4)
        if tid not in tasks:
            return tid
    return "t%08x" % random.randrange(16**8)


def need_task(tasks, tid):
    if tid not in tasks:
        fail("нет задачи «%s». Список: py scripts/board.py status" % tid)
    return tasks[tid]


def cmd_status(args):
    events = load_events()
    tasks, done_flag, _ = build(events)
    print("PROJECT=%s" % ("DONE" if done_flag else "ACTIVE"))
    print("%-16s %5s %9s %11s %8s  %s" % ("роль", "ждут", "в работе", "на приёмке", "принято", "на связи"))
    for role in WORKERS:
        mine = [t for t in tasks.values() if t["assignee"] == role]
        m = alive_minutes(role)
        print(
            "%-16s %5d %9d %11d %8d  %s"
            % (
                role,
                len([t for t in mine if t["state"] in ("new", "rejected")]),
                len([t for t in mine if t["state"] == "taken"]),
                len([t for t in mine if t["state"] == "done"]),
                len([t for t in mine if t["state"] == "accepted"]),
                "—" if m is None else "%d мин назад" % m,
            )
        )
    opened = [t for t in tasks.values() if t["state"] in OPEN_STATES]
    print(
        "Открытых задач: %d; на приёмке: %d; событий: %d"
        % (len(opened), len([t for t in tasks.values() if t["state"] == "done"]), len(events))
    )
    if args.role:
        touch_alive(check_role(args.role))


def cmd_inbox(args):
    role = check_role(args.role)
    events = load_events()
    tasks, done_flag, rcpt = build(events)
    print_inbox(role, events, tasks, done_flag, rcpt, mark=not args.peek)


def cmd_wait(args):
    role = check_role(args.role)
    touch_alive(role)
    seen = read_seen(role)
    deadline = time.time() + max(1, args.timeout)
    known_names = set()
    while True:
        names = set(n for n in (os.listdir(str(EVENTS)) if EVENTS.exists() else []) if n.endswith(".json"))
        if names - known_names:
            known_names = names
            events = load_events()
            tasks, done_flag, rcpt = build(events)
            if any(ev["id"] not in seen and wakes(role, ev, rcpt) for ev in events):
                print_inbox(role, events, tasks, done_flag, rcpt)
                return
        if time.time() >= deadline:
            events = load_events()
            tasks, done_flag, rcpt = build(events)
            todo, work, wait, review = role_tasks(tasks, role)
            print("== Доска: %s ==  PROJECT=%s" % (role, "DONE" if done_flag else "ACTIVE"))
            print(
                "Новых событий нет (ждал %d с). У тебя: в работе %d, ждут %d, тебе на приёмку %d."
                % (args.timeout, len(work), len(todo), len(review))
            )
            touch_alive(role)
            return
        time.sleep(2)


def cmd_task(args):
    frm = check_role(args.frm)
    to = check_role(args.to)
    tasks, _, _ = build(load_events())
    tid = args.id or new_task_id(tasks)
    if tid in tasks:
        fail("задача «%s» уже есть" % tid)
    review = [check_role(r.strip()) for r in (args.review or "").split(",") if r.strip()]
    ev = write_event(
        {
            "type": "task",
            "from": frm,
            "to": to,
            "task": tid,
            "title": args.title.strip(),
            "body": get_text(args),
            "ref": args.ref or "",
            "accept": args.accept or "",
            "kind": args.kind,
            "review": review,
        }
    )
    print("Задача %s создана для %s: «%s»" % (tid, to, short(args.title, 80)))
    return ev


def cmd_take(args):
    role = check_role(args.role)
    tasks, _, _ = build(load_events())
    task = need_task(tasks, args.id)
    if task["assignee"] != role:
        fail("задача %s назначена роли %s, а не %s" % (args.id, task["assignee"], role))
    if task["state"] not in ("new", "rejected", "taken"):
        fail("задача %s в состоянии «%s», взять нельзя" % (args.id, STATE_RU.get(task["state"], task["state"])))
    write_event({"type": "take", "from": role, "task": args.id})
    print("Взято: %s «%s»" % (args.id, short(task["title"], 80)))
    if task["body"]:
        print("Что сделать: " + task["body"])
    if task["ref"]:
        print("Откуда: " + task["ref"])
    if task["accept"]:
        print("Как примут: " + task["accept"])
    for who, kind, note in task["notes"][-3:]:
        print("Заметка (%s, %s): %s" % (who, kind, note))


def cmd_done(args):
    role = check_role(args.role)
    tasks, _, _ = build(load_events())
    task = need_task(tasks, args.id)
    if task["assignee"] != role:
        fail("задача %s назначена роли %s, а не %s" % (args.id, task["assignee"], role))
    if task["state"] in ("accepted", "cancelled"):
        fail("задача %s уже в состоянии «%s»" % (args.id, STATE_RU[task["state"]]))
    write_event({"type": "done", "from": role, "task": args.id, "note": get_text(args), "commit": args.commit or ""})
    who = sorted(set([task["creator"]] + task["review"]) - {role})
    print("Сдано: %s. Приёмка за: %s" % (args.id, ", ".join(who) or "—"))


def cmd_verdict(args, kind):
    frm = check_role(args.frm)
    tasks, _, _ = build(load_events())
    task = need_task(tasks, args.id)
    if task["assignee"] == frm:
        fail("свою задачу принимать нельзя: кто делал — тот не принимает")
    note = get_text(args)
    if kind == "reject" and not note:
        fail("для возврата нужна причина: --text «что не так и как проверить»")
    write_event({"type": kind, "from": frm, "task": args.id, "note": note})
    print(("Принято: %s" if kind == "accept" else "Возвращено на доработку: %s") % args.id)


def cmd_reassign(args):
    frm = check_role(args.frm)
    to = check_role(args.to)
    tasks, _, _ = build(load_events())
    need_task(tasks, args.id)
    write_event({"type": "reassign", "from": frm, "task": args.id, "to": to, "note": get_text(args)})
    print("Задача %s передана роли %s" % (args.id, to))


def cmd_cancel(args):
    frm = check_role(args.frm)
    tasks, _, _ = build(load_events())
    need_task(tasks, args.id)
    write_event({"type": "cancel", "from": frm, "task": args.id, "note": get_text(args)})
    print("Задача %s снята" % args.id)


def cmd_msg(args):
    frm = check_role(args.frm)
    to = check_role(args.to, allow_all=True)
    body = get_text(args)
    if not body:
        fail("пустое сообщение: нужен --text или --file")
    write_event({"type": "msg", "from": frm, "to": to, "body": body})
    print("Отправлено: %s → %s" % (frm, to))


def cmd_show(args):
    events = load_events()
    tasks, _, _ = build(events)
    task = need_task(tasks, args.id)
    print("Задача %s · %s · состояние: %s" % (task["id"], task["kind"], STATE_RU.get(task["state"], task["state"])))
    print("Название: " + task["title"])
    print(
        "От: %s · кому: %s · приёмка: %s"
        % (task["creator"], task["assignee"], ", ".join([task["creator"]] + task["review"]))
    )
    for label, key in (("Что сделать", "body"), ("Откуда", "ref"), ("Как примут", "accept")):
        if task[key]:
            print("%s: %s" % (label, task[key]))
    print("История:")
    for ev in events:
        if ev.get("task") == args.id:
            print("  %s  %s" % (ev.get("ts", "")[:19].replace("T", " "), describe(ev, tasks)))
            if ev.get("note") and ev["type"] in ("done", "accept", "reject", "reassign"):
                print("      " + ev["note"])


def cmd_log(args):
    events = load_events()
    tasks, _, _ = build(events)
    for ev in events[-args.n :]:
        print("%s  %s" % (ev.get("ts", "")[:19].replace("T", " "), describe(ev, tasks)))


def cmd_project(args, kind):
    frm = check_role(args.frm)
    if frm not in ("lead", "hq", "human"):
        fail("объявить проект готовым может только lead")
    write_event({"type": kind, "from": frm, "note": get_text(args)})
    print("PROJECT=%s" % ("DONE" if kind == "project_done" else "ACTIVE"))


def main():
    p = argparse.ArgumentParser(description="Доска команды: задачи и сообщения между ролями")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("status", help="общее состояние")
    s.add_argument("--role")
    s = sub.add_parser("inbox", help="что нового и что на мне")
    s.add_argument("--role", required=True)
    s.add_argument("--peek", action="store_true", help="не отмечать прочитанным")
    s = sub.add_parser("wait", help="ждать новое событие для роли")
    s.add_argument("--role", required=True)
    s.add_argument("--timeout", type=int, default=100)

    s = sub.add_parser("task", help="поставить задачу роли")
    s.add_argument("--from", dest="frm", required=True)
    s.add_argument("--to", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--text")
    s.add_argument("--file")
    s.add_argument("--ref")
    s.add_argument("--accept")
    s.add_argument("--kind", default="work", choices=["work", "bug", "review", "question"])
    s.add_argument("--review", help="кто принимает кроме автора, через запятую")
    s.add_argument("--id")

    for name, hlp in (("take", "взять задачу"), ("done", "сдать задачу")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--role", required=True)
        s.add_argument("--id", required=True)
        if name == "done":
            s.add_argument("--text")
            s.add_argument("--file")
            s.add_argument("--commit")

    for name, hlp in (("accept", "принять задачу"), ("reject", "вернуть на доработку"), ("cancel", "снять задачу")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--from", dest="frm", required=True)
        s.add_argument("--id", required=True)
        s.add_argument("--text")
        s.add_argument("--file")

    s = sub.add_parser("reassign", help="передать задачу другой роли")
    s.add_argument("--from", dest="frm", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--to", required=True)
    s.add_argument("--text")
    s.add_argument("--file")

    s = sub.add_parser("msg", help="сообщение роли или всем (--to all)")
    s.add_argument("--from", dest="frm", required=True)
    s.add_argument("--to", required=True)
    s.add_argument("--text")
    s.add_argument("--file")

    s = sub.add_parser("show", help="задача целиком")
    s.add_argument("--id", required=True)
    s = sub.add_parser("log", help="последние события")
    s.add_argument("--n", type=int, default=30)

    for name in ("project-done", "project-reopen"):
        s = sub.add_parser(name)
        s.add_argument("--from", dest="frm", required=True)
        s.add_argument("--text")
        s.add_argument("--file")

    args = p.parse_args()
    if args.cmd == "status":
        cmd_status(args)
    elif args.cmd == "inbox":
        cmd_inbox(args)
    elif args.cmd == "wait":
        cmd_wait(args)
    elif args.cmd == "task":
        cmd_task(args)
    elif args.cmd == "take":
        cmd_take(args)
    elif args.cmd == "done":
        cmd_done(args)
    elif args.cmd in ("accept", "reject"):
        cmd_verdict(args, args.cmd)
    elif args.cmd == "reassign":
        cmd_reassign(args)
    elif args.cmd == "cancel":
        cmd_cancel(args)
    elif args.cmd == "msg":
        cmd_msg(args)
    elif args.cmd == "show":
        cmd_show(args)
    elif args.cmd == "log":
        cmd_log(args)
    elif args.cmd == "project-done":
        cmd_project(args, "project_done")
    elif args.cmd == "project-reopen":
        cmd_project(args, "project_reopen")
    else:
        p.print_help()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        os._exit(0)
