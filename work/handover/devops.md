# devops — передача дел

**Сдано и работает** (всё в git, `py scripts/check.py --zone devops` → CHECK=OK, 83 + 8 + 15 + 10 тестов):
- `start.bat` → `scripts/dev.py`: запуск всего двойным кликом, сборка для показа через `scripts/serve.py` (пересобирается сама), защита от второго запуска, сброс при первом запуске, случайный служебный ключ банка на запуск, `--public`, `--reset`, `--role`, `--check`.
- `scripts/serve.py`: один адрес — сборка интерфейса + пересылка `/bank/api`, `/agent/api`, `/bank-b/api`, `/registry/api`, SSE без буферизации, CSP и заголовки безопасности, `/_service/*` снаружи закрыт; режим public — закрыты admin и demo-login, лимиты длины и частоты до модели.
- `scripts/check.py` (зоны по Р-45/Р-46, `--summary` → `work/CHECK.md`), `progress.py`, `reset_demo.py`, `release_check.py` (сквозной путь до «исполнен», паспорт, «Почему так?», `--public`), `opmap.py` (→ `work/OPMAP.md`), `setup.py` (`--no-node` для сервера), `pack.py` (архив для сервера).
- `apps/agent/explain/views` — паспорт платежа, «Почему так?» в трёх уровнях, выгрузка журнала (подключено у dev-agent).
- `apps/mcp` (MCP через stdio) и `apps/telegram` (бот, только личные чаты, привязка одноразовым кодом) — приняты.
- `docs/09-deploy.md`: перенос, запуск, проверка перед показом, MCP, раздел «Публикация» по шагам.

**Не закончено (приостановлено режимом экономии):**
- 4.8 «попробуйте сами»: моя часть готова, ждут чужие — `t8cbe` (dev-bank: `POST /v1/auth/guest-login`, срок жизни и лимит песочниц), `t7053` (dev-agent: потолок модели на гостя, `summary_reason=guest_budget`), `tb895` (lead: настройки `HW_GUEST_*`). Пока их нет, `release_check.py --public` пропускает шаг «песочницы гостей».
- MCP: тест «create_payment_draft через MCP → created_via=mcp» пропущен — нужен `t7734` (dev-agent: `POST /v1/operations/{name}` и канал mcp/telegram до банка; сейчас оркестратор ходит в банк с channel=agent).
- Telegram: `install(app)` из `apps/telegram` ещё не вызван в `apps/agent/app.py` (одна строка у dev-agent); уведомление «Telegram привязан» в интернет-банке — в LATER.

**Ловушки:** скрипты импортируют друг друга по короткому имени (`import hwcommon`), в тестах брать модули через `dev.hw` / `dev.reset_demo`, иначе monkeypatch не туда; заголовки HTTP в тестах — только латиница; на портах человека (8100–8103, 5173) роли не запускают — проверять `--role devops`; в Git Bash heredoc портит `\n`, `\t`, `\r` в строках — правки с такими строками делать через Edit.

**Следующим** сделал бы: после ворот этапа 2 вернуть 4.8 (guest-login + потолок гостя → `release_check.py --public --strict` без пропусков), подключить Telegram одной строкой и `t7734`, положить тексты `public.*` в `texts/agent.ru.json`.
