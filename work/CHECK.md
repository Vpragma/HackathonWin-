# Последняя проверка

> `py scripts/check.py --summary` · 28.11.2026 20:38 · служебные скрипты, интерфейс и админ-панель (`devops+dev-web`).
> Файл пишет проверка, руками не правится.

**Одной строкой:** Тестов 108: прошло 108, упало 0, пропущено 0; сборка интерфейса OK; граница безопасности OK (17 passed, 48 deselected in 2.35s). Итог CHECK=OK.

| Шаг | Итог | Подробности |
|---|---|---|
| ruff · scripts | OK |  |
| pytest · scripts | OK | 65 passed in 57.83s |
| граница безопасности (pytest -m security) | OK | 17 passed, 48 deselected in 2.35s |
| npm run test · apps/web | OK |  |
| npm run build · apps/web | OK |  |
| язык: российских терминов нет | OK | 71 файлов, терминов 76 (встроенный список и texts/banned_terms.txt) |
| кодировка: UTF-8 без BOM | OK | 92 файлов |
| ключи: нет в файлах и в git | OK | 407 файлов |
