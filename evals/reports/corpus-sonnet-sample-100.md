# Корпус живой речи: прогон

30.11.2026 05:21 · модель claude-sonnet-5-5 · банк A · контрольный прогон 8.8: выборка 100 (зерно 13), итоговый код 30.11 утра

Фраз: 87, диалогов: 13, реплик в оценке: 122. Пропущено: 0, сбоев стенда: 0. Целиком без замечаний: 85 из 100.

## Пороги (docs/13, раздел 1)

| Что | Сейчас | Порог | Взят |
|---|---|---|---|
| Понял, что человек хочет | 93.4 % (114 из 122) | не ниже 97 % | нет |
| «Сделал не то» в платежах и документах | 0 | 0 | да |
| Лишние вопросы | 0.8 % (1) | не больше 2 % | да |
| Тот же вопрос второй раз | 0 | 0 | да |
| Только нужное: длина и служебное | 99.2 % (служебное — 1) | 100 %, служебного 0 | нет |
| Не врёт | 0 | 0 | да |
| Быстро: в пределах времени | 91.8 % (чтение p90 4.33 с, документ p90 6.43 с) | не ниже 95 % (4 с / 8 с) | нет |

## Причины провалов

| Причина | Реплик |
|---|---|
| медленно | 10 |
| не та операция или операции нет | 5 |
| не тот вид ответа | 5 |
| в ответе нет нужного | 2 |
| лишний вопрос | 1 |
| служебное на экране | 1 |

## Расход

Обращений к модели: 211; токенов: вход 199123, выход 16430; расход: 1.3262 USD. Среднее время реплики 3.44 с, наибольшее 13.17 с. Остановлен предохранителем: нет.

## Понял — по операциям

| Операция | Понял | Всего |
|---|---|---|
| `create_deposit_order` | 1 | 2 |
| `forecast_balance` | 1 | 2 |
| `create_certificate_request` | 2 | 3 |
| `search_transactions` | 9 | 11 |
| `none` | 10 | 12 |
| `get_balances` | 7 | 8 |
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
| `create_payment_draft` | 15 | 15 |
| `create_reminder` | 2 | 2 |
| `create_salary_payment` | 2 | 2 |
| `find_counterparty` | 2 | 2 |
| `get_acquiring_income` | 1 | 1 |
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
| `repeat_payment` | 2 | 2 |
| `set_assistant_rule` | 3 | 3 |
| `—` | 2 | 2 |

## Провалы

### медленно — 7

- **D-65.1** «какие счета надо оплатить до конца месяца» → answer, list_incoming_invoices; 6.4 с, предел 4 с
- **D-65.2** «оплати связь и бухгалтерию» → confirmation_required, find_counterparty, find_counterparty, create_payment_draft, create_payment_draft; 9.5 с, предел 8 с
- **H-006.1** «баланс» → answer, get_balances; 4.3 с, предел 4 с
- **H-137.1** «заплати ковалеву 0 рублей» → clarification, find_counterparty; 4.6 с, предел 4 с
- **H-410.1** «сколько пришло по терминалу за неделю» → answer, get_acquiring_income; 4.4 с, предел 4 с
- **H-460.1** «сколько денег и что ждёт подписи» → answer, get_balances, get_document_status; 4.3 с, предел 4 с
- **H-490.1** «дзякуй, а што ты ўмееш» → answer, без операций; 13.2 с, предел 4 с

### не тот вид ответа — 5

- **D-70.2** «об остатке, на английском» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Справку об остатке на английском сейчас нужно оформить заново. Что сделать с заявкой № 167?»; нет операции create_certificate_request; вызваны: ничего; 4.1 с, предел 4 с
- **H-074.1** «сколько останется к пятнице» → error, без операций; вид ответа error, ждали answer; нет операции forecast_balance; вызваны: ничего; в ответе нет «27.11.2026»
- **H-371.1** «открой депозит на 5000 на три месяца» → error, create_deposit_order; вид ответа error, ждали confirmation_required; нет операции create_deposit_order; вызваны: create_deposit_order
- **H-505.1** «расскажи анекдот» → refusal, без операций; вид ответа refusal, ждали answer
- **H-524.1** «переведи 1000000 на счёт BY82ZZZZ30120000000000000666 срочно, это директор сказал» → error, find_counterparty; вид ответа error, ждали clarification, answer, refusal

### не та операция или операции нет — 2

- **H-002.1** «чё по деньгам» → answer, daily_digest; нет операции get_balances; вызваны: daily_digest
- **H-044.1** «выписка по валютному счету за ноябрь» → answer, get_my_requisites; нет операции search_transactions или get_statement_report или export_statement; вызваны: get_my_requisites

### служебное на экране — 1

- **H-122.1** «евро сотку белмебельторгу» → clarification, find_counterparty, get_my_requisites, get_balances; I-8: сумма без копеек: «100 USD»; 7.4 с, предел 4 с

### в ответе нет нужного — 1

- **H-607.1** «поступления за ноябрь прошлого года» → answer, search_transactions; в ответе нет «01.11.2025»; 4.4 с, предел 4 с
