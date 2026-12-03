"""Запуск сайта на сервере: `python -m apps.site` (docs/21, раздел 1.4).

Один процесс вместо шести: банк А, помощник с ботом, банк Б и реестры слушают только 127.0.0.1, каждый в своём потоке
со своим циклом событий; наружу — один порт (`PORT`), его отдаёт `scripts/serve.py`: готовая сборка экрана и пересылка
к сервисам. Так всё помещается в полгигабайта памяти пробного тарифа.

Секреты — только из окружения сервера. Служебный ключ создаётся на каждый запуск и наружу не уходит. Данные — в каталоге
`HW_DATA_DIR` на постоянном диске; диска нет — при старте всё создаётся заново из исходных данных.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PASSWORD_MIN = 8  # то же правило, что в apps/common/settings.py


def prepare_env(env: dict[str, str]) -> None:
    """Окружение сайта до чтения настроек: режим, адреса, служебный ключ этого запуска."""
    env.setdefault("HW_PUBLIC", "1")
    env.setdefault("HW_PROFILE", "public")
    env.setdefault("HW_PORT_BASE", "8100")
    volume = env.get("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
    env.setdefault("HW_DATA_DIR", volume or str(ROOT / "data" / "site"))
    # пределы гостей держит сервис помощника; общие для всех — мягче, чтобы не мешать готовым клиентам и сотрудникам
    env.setdefault("HW_PUBLIC_RATE_PER_MIN", "40")
    env.setdefault("HW_PUBLIC_CHAT_PER_DAY", "1000")
    env.setdefault("HW_PUBLIC_GUEST_LOGINS_PER_HOUR", "150")  # из одного зала все заходят с одного адреса
    # Банк из ТЗ на сайте — с помощником (слово человека 01.12, 15:15). Модель для него разрешили организаторы:
    # «модели сказали не ограничиваться»; в модель по-прежнему уходят метки вместо имён, УНП и счетов.
    # Это не секреты; закрыть — задать на сервере HW_BANK_TZ=0 или HW_TZ_CLOUD_MODEL=0.
    env.setdefault("HW_BANK_TZ", "1")
    env.setdefault("HW_TZ_CLOUD_MODEL", "1")
    domain = env.get("RAILWAY_PUBLIC_DOMAIN", "").strip()
    if domain:
        env.setdefault("HW_WEB_URL", f"https://{domain}")
        env.setdefault("HW_TRUST_FORWARDED", "1")  # адрес посетителя сообщает прокси хостинга
    for name in SECRET_NAMES:
        if name in env:
            env[name] = clean_secret(name, env[name])
    env["HW_BANK_SERVICE_KEY"] = secrets.token_urlsafe(32)
    env["HW_DEMO_CONSOLE"] = "0"
    env["HW_HOST"] = "127.0.0.1"


SECRET_NAMES = ("AGENT_CLAUDE_API_KEY", "HW_TELEGRAM_TOKEN", "HW_PASSWORD_CLIENT", "HW_PASSWORD_OPERATOR",
                "HW_PASSWORD_ANALYST", "HW_PASSWORD_SECURITY", "HW_PASSWORD_ADMIN")  # fmt: skip


# Как выглядит настоящее значение: по виду отличаем ключ от случайно вставленного рядом текста.
SHAPES = {
    "AGENT_CLAUDE_API_KEY": re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    "HW_TELEGRAM_TOKEN": re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,}"),
}


def clean_secret(name: str, value: str) -> str:
    """Значение без следов вставки: пробелы и переносы по краям, кавычки, «ИМЯ=» в начале, пояснение рядом с ключом."""
    value = value.strip()
    for _ in range(3):
        value = value.removeprefix(f"{name}=").strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'`":
            value = value[1:-1].strip()
    shape = SHAPES.get(name)
    if shape is not None and not shape.fullmatch(value):
        found = shape.findall(value)
        if len(set(found)) == 1:
            return found[0]
    return value


def secret_state(name: str, env: dict[str, str]) -> str:
    """Что с секретом — одним словом, без самого значения: нет, пусто, не подставлен, короткий, есть."""
    if name not in env:
        return "нет"
    value = env[name].strip()
    if not value:
        return "пусто"
    if value.startswith("${{"):
        return "ссылка не подставлена"
    if name.startswith("HW_PASSWORD_") and len(value) < PASSWORD_MIN:
        return f"короче {PASSWORD_MIN} знаков"
    if name in SHAPES and not SHAPES[name].fullmatch(value):
        notes = [text for text, bad in (
            ("пробелы внутри", bool(re.search(r"\s", value))),
            ("не латинские буквы", not value.isascii()),
            ("кавычки", value[:1] in "\"'«`"),
            ("короче настоящего", len(value) < 20),
        ) if bad]  # fmt: skip
        return "не того вида" + (f" ({', '.join(notes)})" if notes else "")
    return "есть"


# Сервисы внутри сайта держат простаивающее соединение дольше, чем пул прокси (у httpx — 5 секунд): при равных сроках
# запрос уходил в соединение, которое сервис уже закрыл, и человек получал 502 «сервис не отвечает» (круг 3, С18).
SERVICE_KEEPALIVE_S = 75


def serve_in_thread(app, port: int, name: str) -> threading.Thread:
    import uvicorn

    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False, timeout_keep_alive=SERVICE_KEEPALIVE_S
    )
    thread = threading.Thread(target=uvicorn.Server(config).run, name=name, daemon=True)
    thread.start()
    return thread


def build_services() -> list[tuple[str, int, object]]:
    from apps.agent.app import create_app as agent_app
    from apps.common.settings import PORT_AGENT, PORT_BANK_A, PORT_BANK_B, PORT_REGISTRY, get_settings
    from apps.mockbank.app import create_app as bank_app
    from apps.mockbank_b.app import create_app as bank_b_app
    from apps.registry.app import create_app as registry_app

    s = get_settings()
    services = [
        ("bank-a", s.port(PORT_BANK_A), bank_app(s)),
        ("bank-b", s.port(PORT_BANK_B), bank_b_app(s)),
        ("registry", s.port(PORT_REGISTRY), registry_app(s)),
        ("agent", s.port(PORT_AGENT), agent_app(s)),
    ]
    from apps.common.settings import PORT_BANK_TZ
    from apps.mockbank_tz.app import available as tz_available
    from apps.mockbank_tz.app import create_app as bank_tz_app

    if tz_available(s):  # банк из ТЗ (оболочка /tz): есть файлы организаторов — поднимаем
        services.append(("bank-tz", s.port(PORT_BANK_TZ), bank_tz_app(s)))
    return services


def wait_ready(ports: list[int], timeout_s: float = 60.0) -> bool:
    import httpx

    deadline = time.monotonic() + timeout_s
    left = list(ports)
    while left and time.monotonic() < deadline:
        for port in list(left):
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=2.0).status_code == 200:
                    left.remove(port)
            except httpx.HTTPError:
                pass
        time.sleep(0.1)
    return not left


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass
    prepare_env(os.environ)  # type: ignore[arg-type]
    import uvicorn

    from apps.common.settings import get_settings
    from scripts.serve import create_app as front_app

    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    services = build_services()
    for name, port, app in services:
        serve_in_thread(app, port, name)
    if not wait_ready([port for _, port, _ in services]):
        print("Сайт не запустился: один из сервисов не ответил", flush=True)
        return 1
    # что включено — без значений: есть или нет
    print(
        "Сайт запущен:",
        f"модель — {settings.effective_llm_provider};",
        f"вход клиента — {'по паролю' if settings.password('client') else 'закрыт'};",
        f"вход сотрудников — {'по паролю' if settings.has_staff_passwords else 'закрыт'};",
        f"бот — {'включён' if settings.telegram_token and settings.telegram_bot_on else 'выключен'}",
        flush=True,
    )
    print("Секреты:", "; ".join(f"{n} — {secret_state(n, dict(os.environ))}" for n in SECRET_NAMES), flush=True)
    uvicorn.run(
        front_app(), host="0.0.0.0", port=int(os.environ.get("PORT") or 8080),  # noqa: S104 — это и есть адрес наружу
        log_level="warning", access_log=False, proxy_headers=False, server_header=False,
    )  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
