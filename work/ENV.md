# Среда

Ведёт `lead`. Проверено 28.11.2026.

## Что установлено

| Что | Версия | Как запускать |
|---|---|---|
| Windows | 10 Pro 10.0.19045 | — |
| Git | 2.56.1 | `git …`, всегда с `--no-pager` для вывода |
| Python (системный) | 3.12.10 по умолчанию; есть ещё 3.10 и 3.9 | `py …` — только для доски |
| Python (проект) | 3.12.10 в `.venv` | `.venv/Scripts/python.exe …`, venv не активировать |
| Node.js | 26.13.1 | `node …` |
| npm | 11.20.0 | `npm … --no-audit --no-fund` |

Всё нужное есть, ставить в систему ничего не надо.

## Python

- Зависимости закреплены в `requirements.txt`. Ставит только `lead`. Нужна новая — задача для `lead`.
- Уже стоят: fastapi, starlette, uvicorn, sse-starlette, python-multipart, pydantic, pydantic-settings,
  python-dotenv, httpx, structlog, anthropic, openpyxl, pyyaml, pytest, pytest-timeout, ruff.
- Настройки ruff и pytest — в `pyproject.toml`. Корень проекта в путях импорта: модули импортируются как
  `apps.common…`, `apps.agent…`, `apps.mockbank…`.
- Каталог с дефисом импортировать нельзя. Банк Б лежит в `apps/mockbank-b/`, а его Python-пакет внутри —
  `apps/mockbank-b/mockbank_b/` (решение в `work/DECISIONS.md`).

## Команды

```
.venv/Scripts/python.exe -m pytest apps/common            # тесты одной зоны
.venv/Scripts/python.exe -m ruff check apps/common        # стиль одной зоны
.venv/Scripts/python.exe scripts/check.py --zone <зона>   # проверка зоны перед коммитом
.venv/Scripts/python.exe scripts/check.py                 # полная проверка (lead и tester)
.venv/Scripts/python.exe scripts/progress.py              # сколько пунктов очереди открыто
py scripts/board.py inbox --role <роль>                   # доска
```

## Переменные для каждой команды

В имени пользователя Windows есть кириллица, поэтому кэши и временные файлы держим внутри проекта:

```
PYTHONUTF8=1
PIP_CACHE_DIR=<проект>/.cache/pip
npm_config_cache=<проект>/.cache/npm
TMP=<проект>/.cache/tmp
TEMP=<проект>/.cache/tmp
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
```

## Порты и данные

Сервис берёт порт из `HW_PORT_BASE` (смещения: +0 агент, +1 банк А, +2 банк Б, +3 реестры, +4 интерфейс,
+5 админ-панель). Данные — из `data/<роль>/`. Базы портов по ролям — в `CLAUDE.md`. Порты 8100–8103 и 5173 —
только для человека (`start.bat`).

## Ключ модели продукта

Файл `.env` есть, его никто не открывает. Рабочий ли ключ — отвечает команда
`.venv/Scripts/python.exe -m apps.common.keycheck`: она печатает только «ключ рабочий», «ключ не рабочий»
или «ключа нет». Итог — в `work/STATUS.md`.

## Браузерные тесты

Playwright через установленный Edge или Chrome (`channel`), браузеры не скачиваются.
