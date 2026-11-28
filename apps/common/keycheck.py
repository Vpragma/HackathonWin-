"""Проверка ключа модели продукта одним дешёвым запросом.

Запуск:  .venv/Scripts/python.exe -m apps.common.keycheck
Печатает ровно одну строку: «ключ рабочий», «ключ не рабочий» или «ключа нет».
Значение ключа и текст ответа сервера не печатаются никогда. С флагом --why добавляется вторая строка —
причина одним словом (auth, credits, network, limit, other), тоже без секретов.

Ключ передаётся клиенту явно из AGENT_CLAUDE_API_KEY. Переменная ANTHROPIC_API_KEY не читается.
"""

from __future__ import annotations

import sys
from typing import Literal

from apps.common.settings import Settings, load_settings

KeyStatus = Literal["ключ рабочий", "ключ не рабочий", "ключа нет"]

CHECK_MODEL = "claude-haiku-5-5"  # самый дешёвый: запрос стоит доли цента


def check_key(settings: Settings | None = None) -> tuple[KeyStatus, str]:
    """Вернуть статус ключа и причину одним словом. Ни ключ, ни ответ сервера наружу не выходят."""
    settings = settings or load_settings()
    if not settings.has_claude_key:
        return "ключа нет", "empty"

    import anthropic

    key = settings.claude_api_key.get_secret_value().strip()  # type: ignore[union-attr]
    client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=30.0)
    try:
        client.messages.create(
            model=CHECK_MODEL,
            max_tokens=16,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": "ok"}],
        )
    except anthropic.AuthenticationError:
        return "ключ не рабочий", "auth"
    except anthropic.PermissionDeniedError:
        return "ключ не рабочий", "auth"
    except anthropic.RateLimitError:
        # Сервер узнал ключ, но сейчас ограничивает частоту: ключ настоящий.
        return "ключ рабочий", "limit"
    except anthropic.BadRequestError as exc:
        reason = "credits" if "credit" in str(getattr(exc, "message", "")).lower() else "other"
        return "ключ не рабочий", reason
    except anthropic.APIStatusError as exc:
        return "ключ не рабочий", "server" if exc.status_code >= 500 else "other"
    except anthropic.APIConnectionError:
        return "ключ не рабочий", "network"
    except Exception:  # noqa: BLE001 — наружу не должно уйти ничего, кроме трёх фраз
        return "ключ не рабочий", "other"
    finally:
        client.close()
    return "ключ рабочий", "ok"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    status, why = check_key()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(status)
    if "--why" in argv:
        print(why)
    return {"ключ рабочий": 0, "ключ не рабочий": 1, "ключа нет": 2}[status]


if __name__ == "__main__":
    raise SystemExit(main())
