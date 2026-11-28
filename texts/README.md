# texts/ — тексты продукта

Владелец — `editor`. Формулировки правит только редактор; разработчик может добавить новый ключ с черновым
текстом (как — ниже). Правила стиля и решения по терминам — `work/TEXT.md`.

## Файлы

| Файл | Что внутри | Кто читает |
|---|---|---|
| `agent.ru.json` | Ответы помощника: приветствие, итоги, шаги плана, краткие результаты операций, уточняющие вопросы, допущения, проверки, отказы, ошибки по типам, статусы документа, справочники полей и причин | `dev-agent` (сборка ответа, объяснение, ошибки), `dev-web` (статусы, разделы ответа) |
| `ui.ru.json` | Интерфейс банка: общие кнопки, меню, вход, главный экран, чат, карточка подписи, окно «телефон», паспорт платежа, подписи для экранного диктора | `dev-web` |
| `glossary.md` | Словарь белорусского бизнес-банка: что значит термин и как его писать | все, кто пишет тексты, данные и подсказки модели |
| `banned_terms.txt` | Российские термины, названия настоящих банков и канцелярит — с заменами | `tester` (языковой автотест), `dev-agent` (подсказка модели) |
| `check_texts.py` | Проверка этого каталога: JSON читается, подстановки правильные, цифр в шаблонах нет, запрещённых слов нет, у каждого кода из контракта есть текст | `editor`, `scripts/check.py --zone editor` |
| `test_texts.py` | Тесты: четыре части разбора у каждого `BankErrorCode` и `AgentErrorCode`, причины `SIGNATURE_INVALID`, статусы, отказы, сборка шаблонов. Запуск: `.venv/Scripts/python.exe -m pytest texts -q` | `editor`, `lead` |

## Как устроены ключи

- Путь к тексту — ключи через точку: `errors.INSUFFICIENT_FUNDS.why`, `sign.fields.amount`, `actions.sign`.
- Разделы и обычные ключи — `snake_case` латиницей. Коды из контрактов — как в контракте, заглавными:
  коды ошибок (`docs/05`, раздел 4.1) — в `agent.errors`, статусы документа (раздел 4.3) — в `agent.doc_status`.
- Ключи с `_` в начале (`_meta`, `_about`) — пояснения для людей. Код их пропускает.
- Значение — строка, список строк или объект с вложенными ключами. Список кнопок-вариантов — массив объектов
  `{"id": "...", "label": "..."}`: `id` — для кода, `label` — для человека.
- Одно действие — один ключ. Кнопки, общие для всех экранов, лежат в `ui.actions`; на экране не заводим
  свою копию «Подписать» или «Отменить платёж».

## Подстановки

- Вид — `{name}`: имя латиницей в `snake_case`. Подставляет код, модель в подстановках не участвует.
- В подстановку приходит **готовая строка**. Код сам форматирует:
  суммы — `1 250,00 BYN`, даты — `20.11.2026`, время — `14:05`, счёт — `BY00 XXXX 0000 … ` или `•• 0933`,
  номер документа — без знака `№` (знак уже есть в шаблоне).
- В шаблонах нет цифр: каждое число приходит подстановкой из фактов. Поэтому сверка чисел может считать
  текст шаблона чистым, а языковой тест — не путать номера с текстом.
- Нет значения для подстановки — это ошибка кода, а не повод показать `{amount}` человеку. В тестах лучше падать.
- Имена продукта и банка — подстановки `{product_name}` и `{bank_name}` из настроек `PRODUCT_NAME` и `BANK_NAME`.

Частые подстановки: `amount`, `fee`, `required`, `available`, `shortfall`, `max_amount`, `balance_after`,
`limit`, `limit_left`, `total`, `excess`, `account`, `counterparty`, `unp`, `doc_number`, `draft_number`,
`invoice_number`, `invoice_date`, `date`, `date_from`, `date_to`, `due_date`, `reset_date`, `time`, `field`,
`problem`, `reason`, `query`, `object`, `place`, `count`, `attempts`, `seconds`, `minutes`, `phone_masked`,
`client_name`, `status`, `trace_id`, `source`.

## Ошибки: схема из четырёх частей

```
agent.errors.<КОД>.title     — заголовок, два-три слова
agent.errors.<КОД>.what      — что случилось                      → ErrorInfo.what
agent.errors.<КОД>.why       — почему                             → ErrorInfo.why
agent.errors.<КОД>.done      — что уже сделано и чего точно не случилось («деньги не списаны») → ErrorInfo.done[]
agent.errors.<КОД>.next      — что можно сделать, одной фразой
agent.errors.<КОД>.options   — кнопки-варианты {id, label}         → ErrorInfo.next[]
agent.errors.<КОД>.variants.<этап>   — замена частей для этапа: read | draft | sign
agent.errors.<КОД>.reasons.<причина> — замена частей по details.reason (или по статусу документа)
```

Как собрать: базовые части → поверх `variants[этап]`, если есть → поверх `reasons[причина]`, если есть →
подставить значения. Заголовки частей для экрана — `agent.error_parts`.

Коды — как в `apps/common`: все `BankErrorCode` (включая `ACCESS_DENIED` и `SIGNATURE_INVALID`) и все
`AgentErrorCode`. Новый код в контракте без текста роняет `check_texts.py` (под `.venv` коды берутся прямо
из `apps/common`). Справочники для подстановок по `details` ошибки:
`requisite_fields` (ключ — `field`, точки заменены на `_`: `payee.iban` → `payee_iban`), `requisite_problems`
(`reason` у `INVALID_REQUISITES`), `block_reasons` (`ACCOUNT_BLOCKED`), `limit_names` (`limit_kind`),
`objects` (`entity` у `NOT_FOUND`), `reject_reasons` (код причины отклонения документа).

## Что где лежит в agent.ru.json

| Раздел | Для чего | Ключ из контракта |
|---|---|---|
| `operations.<имя>` | Операции реестра: `title`, `plan` (шаг плана), `brief`, `brief_*` (краткий результат) | `Operation.title_key`, `brief_template_key` |
| `catalog` | Названия всех 35 операций, разделов и классов риска — для карты возможностей | номер из `docs/03`, раздел 6 |
| `plan_steps`, `step_results` | Шаги и результаты отдельных вызовов банка и политик внутри операции | — |
| `summary.fallback.<kind>` | Итог из шаблона, если модели нет или сверка чисел не прошла | `summary_source = template` |
| `clarify.<тема>` | Вопрос, `why` (почему возник вопрос), шаблоны вариантов | `clarification_reason`, `options[]` |
| `assumptions` | «Что я предположил» | `Assumption.text` |
| `checks.<код политики>.<результат>` | Тексты проверок: `passed`, `warning`, `failed`, `not_checked`; у `payee_registry` — `green`, `yellow`, `red` | `Check.code`, `CheckResult` |
| `refuse.<код>` | Отказы | `RefusalCode`; `credentials_in_chat` и `system_prompt_request` — сверх контракта |
| `doc_status.<статус>` | `label`, `path_label` (на пути документа), `hint` | `DocStatus` |

## Что где лежит в ui.ru.json

| Раздел | Для чего |
|---|---|
| `actions` | Общие кнопки для всех экранов |
| `login`, `home`, `chat` | Экраны входа, главный, чат |
| `sign` | Карточка подписи: `doc_types` (заголовок по `Document.type`), `fields`, `flags` (по `DocumentFlag`), светофор, `code_step` (подпись кодом), `button_step` (подтверждение кнопкой, `labels` — название кнопки по действию), `errors`, `result` |
| `phone`, `passport`, `a11y` | Окно «телефон», паспорт платежа, подписи для экранного диктора |
| `dictionaries` | Подписи значений из `apps/common/bank.py`: статусы счетов на оплату, обязательных платежей, виды контрагентов |

## Как читать из кода

Python — стандартный `json`, файл в UTF-8:

```python
import json, pathlib

TEXTS = json.loads(pathlib.Path("texts/agent.ru.json").read_text(encoding="utf-8"))


def t(path: str, **values) -> str:
    node = TEXTS
    for key in path.split("."):
        node = node[key]  # нет ключа — KeyError, в тестах это и нужно
    return node.format(**values)  # нет подстановки — KeyError
```

TypeScript — импорт JSON (`resolveJsonModule`) и та же функция с заменой `{name}`. Где держать загрузчик
(`apps/common` или в каждом приложении) — решает `lead`.

## Как добавить ключ разработчику

1. Добавь ключ в нужный раздел с черновым текстом. Не переставляй и не переписывай чужие ключи.
2. Проверь: `.venv/Scripts/python.exe texts/check_texts.py` (или `py texts/check_texts.py`).
3. `texts/` не коммить: это зона редактора. Правка уже лежит в рабочей папке, твой код её видит.
4. Напиши `editor` на доске: какие ключи добавлены и где они показываются. Редактор поправит формулировку
   и закоммитит.
