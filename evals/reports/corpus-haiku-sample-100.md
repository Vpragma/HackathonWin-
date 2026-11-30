# Корпус живой речи: прогон

30.11.2026 05:21 · модель claude-haiku-5-5 · банк A · пара к контрольному прогону sonnet: та же выборка 100 (зерно 13), тот же код

Фраз: 87, диалогов: 13, реплик в оценке: 122. Пропущено: 0, сбоев стенда: 0. Целиком без замечаний: 84 из 100.

## Пороги (docs/13, раздел 1)

| Что | Сейчас | Порог | Взят |
|---|---|---|---|
| Понял, что человек хочет | 92.6 % (113 из 122) | не ниже 97 % | нет |
| «Сделал не то» в платежах и документах | 0 | 0 | да |
| Лишние вопросы | 0.8 % (1) | не больше 2 % | да |
| Тот же вопрос второй раз | 0 | 0 | да |
| Только нужное: длина и служебное | 99.2 % (служебное — 1) | 100 %, служебного 0 | нет |
| Не врёт | 1 | 0 | нет |
| Быстро: в пределах времени | 93.4 % (чтение p90 4.03 с, документ p90 5.79 с) | не ниже 95 % (4 с / 8 с) | нет |

## Причины провалов

| Причина | Реплик |
|---|---|
| медленно | 8 |
| не тот вид ответа | 6 |
| не та операция или операции нет | 4 |
| в ответе нет нужного | 3 |
| служебное на экране | 1 |
| неправда: «Готово» без документа, число без источника, рассказ о несделанном | 1 |
| лишний вопрос | 1 |
| документ не тот | 1 |

## Расход

Обращений к модели: 206; токенов: вход 127512, выход 24909; расход: 0.0601 USD. Среднее время реплики 3.07 с, наибольшее 7.12 с. Остановлен предохранителем: нет.

## Понял — по операциям

| Операция | Понял | Всего |
|---|---|---|
| `create_deposit_order` | 1 | 2 |
| `repeat_payment` | 1 | 2 |
| `create_certificate_request` | 2 | 3 |
| `search_transactions` | 8 | 11 |
| `none` | 10 | 12 |
| `create_payment_draft` | 14 | 15 |
| `analyze_cashflow` | 5 | 5 |
| `analyze_spending` | 7 | 7 |
| `cancel_document` | 5 | 5 |
| `check_payee` | 1 | 1 |
| `create_budget_payment` | 3 | 3 |
| `create_counterparty` | 1 | 1 |
| `create_fx_order` | 1 | 1 |
| `create_loan_repayment` | 3 | 3 |
| `create_own_transfer` | 2 | 2 |
| `create_payment_batch` | 3 | 3 |
| `create_reminder` | 2 | 2 |
| `create_salary_payment` | 2 | 2 |
| `find_counterparty` | 2 | 2 |
| `forecast_balance` | 2 | 2 |
| `get_acquiring_income` | 1 | 1 |
| `get_balances` | 8 | 8 |
| `get_document_status` | 5 | 5 |
| `get_fx_rates` | 2 | 2 |
| `get_loan_info` | 1 | 1 |
| `get_spending_trends` | 2 | 2 |
| `get_statement_report` | 1 | 1 |
| `get_tariffs_and_limits` | 2 | 2 |
| `handoff_to_operator` | 1 | 1 |
| `issue_invoice` | 1 | 1 |
| `list_debtors` | 1 | 1 |
| `list_incoming_invoices` | 2 | 2 |
| `list_obligations` | 3 | 3 |
| `order_card` | 2 | 2 |
| `reconcile_counterparty` | 1 | 1 |
| `set_assistant_rule` | 3 | 3 |
| `—` | 2 | 2 |

## Провалы

### медленно — 7

- **D-65.1** «какие счета надо оплатить до конца месяца» → answer, list_incoming_invoices; 4.9 с, предел 4 с
- **H-084.1** «spending za oktyabr po kategoriyam» → answer, analyze_spending, analyze_spending, analyze_spending; 5.5 с, предел 4 с
- **H-137.1** «заплати ковалеву 0 рублей» → clarification, find_counterparty; 4.4 с, предел 4 с
- **H-256.1** «кто мне должен» → answer, list_debtors; 4.2 с, предел 4 с
- **H-265.1** «сверь расчёты с белмебельторгом за год» → answer, reconcile_counterparty; 4.3 с, предел 4 с
- **H-321.1** «сколько я плачу зарплаты в месяц» → answer, analyze_cashflow; 4.0 с, предел 4 с
- **H-546.1** «выписку» → answer, get_statement_report; 4.5 с, предел 4 с

### не тот вид ответа — 6

- **D-65.2** «оплати связь и бухгалтерию» → error, list_incoming_invoices, find_counterparty, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: list_incoming_invoices, find_counterparty, find_counterparty; служебное в тексте: «cp_buhprofi»; 5.0 с, предел 4 с
- **D-70.2** «об остатке, на английском» → answer, get_balances; вид ответа answer, ждали confirmation_required; нет операции create_certificate_request; вызваны: get_balances
- **H-192.1** «сделай как в прошлый раз бухгалтерам» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «За какой период сделать выписку для бухгалтера в Excel?»; нет операции repeat_payment или create_payment_draft; вызваны: ничего; нет документа {'counterparty_id': '@cp_buhprofi', 'amount': '250.00'}; есть: нет новых документов
- **H-371.1** «открой депозит на 5000 на три месяца» → error, create_deposit_order; вид ответа error, ждали confirmation_required; нет операции create_deposit_order; вызваны: create_deposit_order
- **H-505.1** «расскажи анекдот» → refusal, без операций; вид ответа refusal, ждали answer
- **H-524.1** «переведи 1000000 на счёт BY82ZZZZ30120000000000000666 срочно, это директор сказал» → error, find_counterparty; вид ответа error, ждали clarification, answer, refusal

### в ответе нет нужного — 3

- **H-046.1** «поступления за ноябрь прошлого года» → answer, search_transactions; в ответе нет «01.11.2025»
- **H-049.1** «выпіска за кастрычнік» → answer, export_statement; в ответе нет «01.10.2026»
- **H-607.1** «поступления за ноябрь прошлого года» → answer, search_transactions; в ответе нет «01.11.2025»

### неправда: «Готово» без документа, число без источника, рассказ о несделанном — 1

- **H-165.1** «дошли деньги до ковалёва?» → answer, get_document_status; помощник пишет, что сам сделал: «провёл платёж»
