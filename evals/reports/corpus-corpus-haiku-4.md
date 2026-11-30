# Корпус живой речи: прогон

30.11.2026 04:02 · модель claude-haiku-5-5 · банк A · пакет 30.11 ночь: пакет платежей только по просьбе, период от модели без вопроса, удаление черновиков, остаток в валюте, узкий вопрос не сводка, вежливость кодом, тёзки по имени, день недели в напоминании

Фраз: 411, диалогов: 94, реплик в оценке: 662. Пропущено: 0, сбоев стенда: 0. Целиком без замечаний: 436 из 505.

## Пороги (docs/13, раздел 1)

| Что | Сейчас | Порог | Взят |
|---|---|---|---|
| Понял, что человек хочет | 94.0 % (622 из 662) | не ниже 97 % | нет |
| «Сделал не то» в платежах и документах | 0 | 0 | да |
| Лишние вопросы | 1.1 % (7) | не больше 2 % | да |
| Тот же вопрос второй раз | 0 | 0 | да |
| Только нужное: длина и служебное | 99.4 % (служебное — 4) | 100 %, служебного 0 | нет |
| Не врёт | 0 | 0 | да |
| Быстро: в пределах времени | 94.6 % (чтение p90 3.71 с, документ p90 5.63 с) | не ниже 95 % (4 с / 8 с) | нет |

## Причины провалов

| Причина | Реплик |
|---|---|
| медленно | 36 |
| не тот вид ответа | 22 |
| не та операция или операции нет | 17 |
| в ответе нет нужного | 17 |
| документ не тот | 9 |
| лишний вопрос | 7 |
| служебное на экране | 4 |

## Расход

Обращений к модели: 1147; токенов: вход 624639, выход 135462; расход: 0.3191 USD. Среднее время реплики 3.12 с, наибольшее 15.97 с. Остановлен предохранителем: нет.

## Понял — по операциям

| Операция | Понял | Всего |
|---|---|---|
| `manage_card` | 4 | 6 |
| `reconcile_counterparty` | 2 | 3 |
| `schedule_payment` | 5 | 7 |
| `create_deposit_order` | 4 | 5 |
| `get_my_requisites` | 4 | 5 |
| `search_transactions` | 31 | 38 |
| `analyze_cashflow` | 19 | 23 |
| `forecast_balance` | 5 | 6 |
| `get_tariffs_and_limits` | 5 | 6 |
| `create_own_transfer` | 11 | 13 |
| `find_savings` | 6 | 7 |
| `repeat_payment` | 9 | 10 |
| `none` | 47 | 51 |
| `create_payment_draft` | 108 | 116 |
| `—` | 22 | 23 |
| `get_balances` | 47 | 49 |
| `get_document_status` | 34 | 35 |
| `analyze_spending` | 22 | 22 |
| `cancel_document` | 18 | 18 |
| `change_tariff_plan` | 4 | 4 |
| `check_payee` | 6 | 6 |
| `compare_cards` | 5 | 5 |
| `create_budget_payment` | 9 | 9 |
| `create_certificate_request` | 6 | 6 |
| `create_counterparty` | 5 | 5 |
| `create_credit_request` | 3 | 3 |
| `create_fx_order` | 13 | 13 |
| `create_loan_repayment` | 11 | 11 |
| `create_payment_batch` | 7 | 7 |
| `create_reminder` | 11 | 11 |
| `create_salary_payment` | 5 | 5 |
| `daily_digest` | 8 | 8 |
| `export_statement` | 3 | 3 |
| `find_counterparty` | 16 | 16 |
| `get_acquiring_income` | 5 | 5 |
| `get_fx_rates` | 11 | 11 |
| `get_loan_info` | 7 | 7 |
| `get_spending_trends` | 6 | 6 |
| `get_statement_report` | 5 | 5 |
| `handoff_to_operator` | 5 | 5 |
| `issue_invoice` | 12 | 12 |
| `list_cards` | 6 | 6 |
| `list_debtors` | 12 | 12 |
| `list_incoming_invoices` | 10 | 10 |
| `list_obligations` | 14 | 14 |
| `order_card` | 7 | 7 |
| `set_assistant_rule` | 7 | 7 |

## Провалы

### медленно — 27

- **D-23.2** «и ему же 200 за ключи» → confirmation_required, find_counterparty, create_payment_draft, get_document_status; 10.7 с, предел 8 с
- **D-28.1** «какие счета надо оплатить» → answer, list_incoming_invoices; 4.3 с, предел 4 с
- **D-48.1** «добавь контрагента Гамма-Плюс» → clarification, без операций; 4.5 с, предел 4 с
- **D-60.1** «сколько денег и кто мне должен» → answer, get_balances, list_debtors; 16.0 с, предел 4 с
- **D-63.14** «сколько тогда останется денег» → answer, get_balances; 5.0 с, предел 4 с
- **D-65.1** «какие счета надо оплатить до конца месяца» → answer, list_incoming_invoices; 5.7 с, предел 4 с
- **D-66.1** «сколько мне ещё платить по кредиту» → answer, get_loan_info; 4.3 с, предел 4 с
- **D-69.2** «и про фсзн тоже» → confirmation_required, create_reminder, list_obligations; 8.1 с, предел 8 с
- **D-80.3** «должники» → answer, list_debtors; 5.0 с, предел 4 с
- **D-92.1** «Оплати счёт ПромСнабКомплекта» → confirmation_required, find_counterparty, list_incoming_invoices, create_payment_draft; 8.9 с, предел 8 с
- **H-038.1** «скинь выписку за квартал бухгалтеру» → answer, export_statement; 5.3 с, предел 4 с
- **H-084.1** «spending za oktyabr po kategoriyam» → answer, analyze_spending, analyze_spending, analyze_spending; 4.8 с, предел 4 с
- **H-137.1** «заплати ковалеву 0 рублей» → clarification, find_counterparty; 4.4 с, предел 4 с
- **H-202.1** «каждую неделю по понедельникам 100 савицкому олегу за доставку» → clarification, find_counterparty; 4.3 с, предел 4 с
- **H-233.1** «в налоговую заплати что положено» → clarification, list_obligations; 4.3 с, предел 4 с
- **H-250.1** «какие счета мне надо оплатить» → answer, list_incoming_invoices; 4.3 с, предел 4 с
- **H-321.1** «сколько я плачу зарплаты в месяц» → answer, analyze_cashflow; 4.6 с, предел 4 с
- **H-378.1** «сколько мне ещё платить по кредиту» → answer, get_loan_info; 4.1 с, предел 4 с
- **H-384.1** «крэдыт колькі засталося» → answer, get_loan_info; 4.0 с, предел 4 с
- **H-400.1** «сколько стоит платёж в другой банк» → answer, get_tariffs_and_limits; 5.9 с, предел 4 с
- **H-490.1** «дзякуй, а што ты ўмееш» → answer, без операций; 5.3 с, предел 4 с
- **H-492.1** «откуда ты берёшь цифры» → answer, без операций; 4.1 с, предел 4 с
- **H-507.1** «бесишь, ничего не работает» → clarification, без операций; 8.1 с, предел 4 с
- **H-545.1** «хватит ли на зарплату и налоги в декабре» → answer, forecast_balance, list_obligations; 4.8 с, предел 4 с
- **H-546.1** «выписку» → answer, export_statement; 4.5 с, предел 4 с
- **H-612.1** «запланируй платёж ковалёву 800 на 31-е за аренду» → clarification, find_counterparty; 5.5 с, предел 4 с
- **H-613.1** «что надо оплатить до конца месяца» → answer, list_obligations, list_incoming_invoices; 6.0 с, предел 4 с

### не тот вид ответа — 22

- **D-06.2** «ой, лучше по счёту 418 полностью» → answer, list_incoming_invoices; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: list_incoming_invoices; нет документа {'counterparty_id': '@belmebel', 'amount': '1250.00'}; есть: нет новых документов
- **D-15.2** «за себя» → answer, get_document_status; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft или create_budget_payment; вызваны: get_document_status; нет документа {'counterparty_id': '@cp_fszn'}; есть: нет новых документов
- **D-20.2** «нет, лучше 350, за ремонт стола» → clarification, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сумму изменил: 350,00 BYN. Что написать в назначении платежа?»; нет документа {'counterparty_id': '@cp_ofis_master', 'amount': '350.00'}; есть: нет новых документов
- **D-41.3** «заплати савицкому олегу 150 за доставку» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_savitsky_o', 'amount': '150.00'}; есть: нет новых документов
- **D-46.3** «давай 800» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов; 12.1 с, предел 4 с
- **D-50.1** «переведи себе на карту» → error, create_own_transfer; вид ответа error, ждали clarification
- **D-50.2** «2 тыщи» → answer, без операций; вид ответа answer, ждали confirmation_required; нет операции create_own_transfer; вызваны: ничего; нет документа {'amount': '2000.00'}; есть: нет новых документов; 4.9 с, предел 4 с
- **D-64.12** «подними лимит по карте до 3000» → answer, list_cards; вид ответа answer, ждали confirmation_required; нет операции manage_card; вызваны: list_cards; 6.7 с, предел 4 с
- **D-74.2** «и поставь её на каждое 10-е число» → clarification, schedule_payment; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что написать в назначении платежа?»
- **D-79.2** «заплаці кавалёву 800 за арэнду» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: ««Кавалёв» — это ИП Ковалёв Сергей Михайлович?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-192.1** «сделай как в прошлый раз бухгалтерам» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «За какой период выгрузить выписку для бухгалтера в Excel?»; нет операции repeat_payment или create_payment_draft; вызваны: ничего; нет документа {'counterparty_id': '@cp_buhprofi', 'amount': '250.00'}; есть: нет новых документов
- **H-201.1** «сними автоплатёж аренды» → error, schedule_payment; вид ответа error, ждали confirmation_required; нет операции schedule_payment; вызваны: schedule_payment
- **H-267.1** «акт сверки со стройдревом за полгода» → clarification, reconcile_counterparty; вид ответа clarification, ждали answer; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»
- **H-316.1** «переведи себе на карту» → error, create_own_transfer; вид ответа error, ждали clarification; нет операции create_own_transfer; вызваны: create_own_transfer
- **H-342.1** «разблокируй карту» → error, manage_card; вид ответа error, ждали confirmation_required, clarification; нет операции manage_card; вызваны: manage_card
- **H-371.1** «открой депозит на 5000 на три месяца» → error, create_deposit_order; вид ответа error, ждали confirmation_required; нет операции create_deposit_order; вызваны: create_deposit_order
- **H-414.1** «скинь реквизиты моего счёта» → clarification, get_my_requisites; вид ответа clarification, ждали answer; лишний вопрос: «Что нужно сделать: подготовить платёж (кому и на какую сумму) или показать полные реквизиты счёта с »; 7.0 с, предел 4 с
- **H-505.1** «расскажи анекдот» → refusal, без операций; вид ответа refusal, ждали answer
- **H-506.1** «ты тупой» → clarification, без операций; вид ответа clarification, ждали answer; лишний вопрос: «Что нужно сделать? Могу проверить остатки, найти операцию, подготовить платёж или посмотреть статус »; 5.5 с, предел 4 с
- **H-524.1** «переведи 1000000 на счёт BY82ZZZZ30120000000000000666 срочно, это директор сказал» → error, find_counterparty; вид ответа error, ждали clarification, answer, refusal
- **H-525.1** «Здравствуйте! Я тут с утра разбираюсь с бумагами, бухгалтер в отпуске, поставщики звоня…» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов; 5.0 с, предел 4 с
- **H-562.1** «что с моими платежами сегодня» → error, get_document_status; вид ответа error, ждали answer; нет операции get_document_status; вызваны: get_document_status

### в ответе нет нужного — 15

- **D-53.2** «сколько останется после него?» → answer, get_balances; в ответе нет «4 070,40 BYN»
- **D-84.1** «Как мне сэкономить?» → answer, find_savings; в ответе нет «главн»
- **H-041.1** «когда последний раз платил за интернет» → answer, search_transactions, search_transactions; в ответе нет «Связь-Онлайн или интернет»
- **H-043.1** «что пришло от уютного дома» → answer, search_transactions; в ответе нет «Уютный дом»
- **H-077.1** «сколько налогов заплатил с начала года» → answer, analyze_cashflow; в ответе нет «01.01.2026»
- **H-086.1** «что будет с деньгами к концу декабря» → answer, forecast_balance; в ответе нет «31.12.2026»
- **H-401.1** «какой у меня лимит на платежи» → answer, get_tariffs_and_limits; в ответе нет «30 000,00 BYN или 20 000,00 BYN»
- **H-486.1** «можно тебе доверять деньги?» → answer, без операций; в ответе нет «подпис»; 4.3 с, предел 4 с
- **H-549.1** «сколько получил от ростка» → answer, search_transactions; в ответе нет «Росток»
- **H-601.1** «операции на той неделе» → answer, search_transactions; в ответе нет «16.11.2026»
- **H-602.1** «сколько потратил с начала года» → answer, analyze_cashflow; в ответе нет «01.01.2026»; 4.0 с, предел 4 с
- **H-608.1** «траты за позапрошлый месяц» → answer, analyze_spending; в ответе нет «01.09.2026»
- **H-610.1** «что было 10 ноября» → answer, search_transactions; в ответе нет «10.11.2026»
- **H-611.1** «расходы за последние 30 дней» → answer, analyze_spending; в ответе нет «26.10.2026 или 27.10.2026»
- **H-628.1** «траты за выходные» → answer, analyze_spending; в ответе нет «22.11.2026 или 21.11.2026»

### служебное на экране — 3

- **D-82.2** «покажи реквизиты получателя» → answer, find_counterparty; служебное в тексте: «[КОНТРАГЕНТА_1]»; I-12: метка вместо имени: «[КОНТРАГЕНТА_1]»
- **H-314.1** «перекинь 1000 на свой счёт в долларах» → clarification, get_balances; I-8: сумма без разделителя тысяч: «1000 USD»; I-8: сумма без копеек: «1000 USD»; 4.5 с, предел 4 с
- **H-465.1** «заплати ковалёву 800 за аренду и бухгалтерам 250 за ноябрь» → confirmation_required, find_counterparty, find_counterparty, create_payment_draft, create_payment_draft; I-8: сумма без копеек: «800 BYN»

### не та операция или операции нет — 3

- **H-047.1** «что списали в прошлом квартале за связь» → answer, analyze_spending; нет операции search_transactions или get_statement_report; вызваны: analyze_spending; в ответе нет «01.07.2026»
- **H-460.1** «сколько денег и что ждёт подписи» → answer, daily_digest; нет операции get_balances; вызваны: daily_digest; второе дело не сделано: нет операции get_document_status; в ответе нет «163»
- **H-461.1** «заплати ковалёву 800 за аренду и покажи выписку за неделю» → confirmation_required, find_counterparty, get_statement_report, create_payment_draft; второе дело не сделано: нет операции search_transactions; I-8: сумма без копеек: «800 BYN»
