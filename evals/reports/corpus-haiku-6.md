# Корпус живой речи: прогон

30.11.2026 07:06 · модель claude-haiku-5-5 · банк A · итог утра 30.11: живой проход, судья, периоды словами, вопрос о сумме, второе дело за карточкой, антимошенник без второй попытки модели

Фраз: 421, диалогов: 95, реплик в оценке: 675. Пропущено: 0, сбоев стенда: 0. Целиком без замечаний: 429 из 516.

## Пороги (docs/13, раздел 1)

| Что | Сейчас | Порог | Взят |
|---|---|---|---|
| Понял, что человек хочет | 94.4 % (637 из 675) | не ниже 97 % | нет |
| «Сделал не то» в платежах и документах | 0 | 0 | да |
| Лишние вопросы | 1.0 % (7) | не больше 2 % | да |
| Тот же вопрос второй раз | 0 | 0 | да |
| Только нужное: длина и служебное | 99.4 % (служебное — 3) | 100 %, служебного 0 | нет |
| Не врёт | 0 | 0 | да |
| Быстро: в пределах времени | 92.1 % (чтение p90 4.03 с, документ p90 5.97 с) | не ниже 95 % (4 с / 8 с) | нет |

## Причины провалов

| Причина | Реплик |
|---|---|
| медленно | 53 |
| не тот вид ответа | 24 |
| не та операция или операции нет | 18 |
| в ответе нет нужного | 12 |
| документ не тот | 9 |
| лишний вопрос | 7 |
| служебное на экране | 3 |
| длинный ответ | 1 |
| в ответе то, чего быть не должно | 1 |

## Расход

Обращений к модели: 1154; токенов: вход 568260, выход 141069; расход: 0.3195 USD. Среднее время реплики 3.15 с, наибольшее 15.91 с. Остановлен предохранителем: нет.

## Понял — по операциям

| Операция | Понял | Всего |
|---|---|---|
| `manage_card` | 4 | 6 |
| `reconcile_counterparty` | 2 | 3 |
| `create_counterparty` | 4 | 5 |
| `create_deposit_order` | 4 | 5 |
| `create_certificate_request` | 5 | 6 |
| `get_tariffs_and_limits` | 5 | 6 |
| `find_savings` | 6 | 7 |
| `schedule_payment` | 6 | 7 |
| `search_transactions` | 33 | 38 |
| `none` | 47 | 53 |
| `create_budget_payment` | 8 | 9 |
| `repeat_payment` | 9 | 10 |
| `create_payment_draft` | 108 | 118 |
| `create_own_transfer` | 12 | 13 |
| `find_counterparty` | 15 | 16 |
| `analyze_cashflow` | 22 | 23 |
| `—` | 23 | 24 |
| `get_document_status` | 34 | 35 |
| `get_balances` | 49 | 50 |
| `analyze_spending` | 23 | 23 |
| `cancel_document` | 19 | 19 |
| `change_tariff_plan` | 4 | 4 |
| `check_payee` | 6 | 6 |
| `compare_cards` | 5 | 5 |
| `create_credit_request` | 3 | 3 |
| `create_fx_order` | 13 | 13 |
| `create_loan_repayment` | 11 | 11 |
| `create_payment_batch` | 7 | 7 |
| `create_reminder` | 11 | 11 |
| `create_salary_payment` | 5 | 5 |
| `daily_digest` | 8 | 8 |
| `export_statement` | 3 | 3 |
| `forecast_balance` | 7 | 7 |
| `get_acquiring_income` | 5 | 5 |
| `get_fx_rates` | 12 | 12 |
| `get_loan_info` | 7 | 7 |
| `get_my_requisites` | 6 | 6 |
| `get_spending_trends` | 6 | 6 |
| `get_statement_report` | 5 | 5 |
| `handoff_to_operator` | 5 | 5 |
| `issue_invoice` | 12 | 12 |
| `list_cards` | 7 | 7 |
| `list_debtors` | 12 | 12 |
| `list_incoming_invoices` | 10 | 10 |
| `list_obligations` | 15 | 15 |
| `order_card` | 7 | 7 |
| `set_assistant_rule` | 7 | 7 |

## Провалы

### медленно — 48

- **D-24.1** «заплати ковалёву 800 за аренду» → confirmation_required, find_counterparty, create_payment_draft; 9.9 с, предел 8 с
- **D-25.1** «покажи траты за ноябрь» → answer, analyze_spending; 5.4 с, предел 4 с
- **D-26.1** «сколько я потратил в октябре» → answer, analyze_cashflow; 5.3 с, предел 4 с
- **D-56.2** «сколько денег» → answer, get_balances; 6.1 с, предел 4 с
- **D-60.1** «сколько денег и кто мне должен» → answer, get_balances, list_debtors; 5.3 с, предел 4 с
- **D-63.14** «сколько тогда останется денег» → answer, get_balances; 5.4 с, предел 4 с
- **D-65.1** «какие счета надо оплатить до конца месяца» → answer, list_incoming_invoices; 5.9 с, предел 4 с
- **D-65.2** «оплати связь и бухгалтерию» → confirmation_required, find_counterparty, find_counterparty, list_incoming_invoices, create_payment_draft, create_payment_draft; 11.6 с, предел 8 с
- **D-77.2** «а у Гончарова сколько?» → refusal, без операций; 4.1 с, предел 4 с
- **D-91.1** «Оплати счёт от Белмебельторга за фурнитуру и скажи, хватит ли потом на подоходный» → confirmation_required, find_counterparty, list_incoming_invoices, create_payment_draft, list_obligations; 9.6 с, предел 8 с
- **D-92.1** «Оплати счёт ПромСнабКомплекта» → clarification, find_counterparty, list_incoming_invoices; 5.3 с, предел 4 с
- **D-98.1** «Есть что важное на сегодня?» → answer, daily_digest; 4.4 с, предел 4 с
- **H-001.1** «Сколько денег на счёте?» → answer, get_balances; 4.7 с, предел 4 с
- **H-002.1** «чё по деньгам» → answer, get_balances; 4.2 с, предел 4 с
- **H-008.1** «колькі грошай на рахунку» → answer, get_balances; 6.2 с, предел 4 с
- **H-010.1** «скольо денег на расчетном» → answer, get_balances; 7.5 с, предел 4 с
- **H-038.1** «скинь выписку за квартал бухгалтеру» → answer, export_statement; 4.8 с, предел 4 с
- **H-074.1** «сколько останется к пятнице» → answer, forecast_balance; 4.9 с, предел 4 с
- **H-125.1** «переведи белмебельторгу две с половиной тысячи за фурнитуру» → confirmation_required, find_counterparty, create_payment_draft; 12.3 с, предел 8 с
- **H-128.1** «срочно заплати ковалёву 800 за аренду» → confirmation_required, find_counterparty, create_payment_draft; 8.9 с, предел 8 с
- **H-129.1** «заплати по унп 993000023 800 рублей за аренду» → confirmation_required, find_counterparty, create_payment_draft; 9.0 с, предел 8 с
- **H-137.1** «заплати ковалеву 0 рублей» → clarification, find_counterparty; 9.2 с, предел 4 с
- **H-138.1** «заплати ковалёву 100000 за аренду» → error, find_counterparty, create_payment_draft; 15.9 с, предел 8 с
- **H-141.1** «заплати ковалёву 800 за аренду за декабрь» → confirmation_required, find_counterparty, create_payment_draft; 8.0 с, предел 8 с
- **H-143.1** «оплати связь-онлайн 64,90» → confirmation_required, find_counterparty, create_payment_draft; 10.2 с, предел 8 с
- **H-202.1** «каждую неделю по понедельникам 100 савицкому олегу за доставку» → clarification, find_counterparty; 5.3 с, предел 4 с
- **H-204.1** «закрой все счета на этой неделе» → clarification, без операций; 4.8 с, предел 4 с
- **H-233.1** «в налоговую заплати что положено» → clarification, list_obligations; 5.1 с, предел 4 с
- **H-250.1** «какие счета мне надо оплатить» → answer, list_incoming_invoices; 4.5 с, предел 4 с
- **H-370.1** «положи свободные 3000 на месяц» → confirmation_required, create_deposit_order; 10.3 с, предел 8 с
- **H-414.1** «скинь реквизиты моего счёта» → answer, get_my_requisites; 6.5 с, предел 4 с
- **H-418.1** «сколько стоит справка» → answer, get_tariffs_and_limits; 7.8 с, предел 4 с
- **H-463.1** «оплати счёт белмебельторга и скажи, хватит ли потом на подоходный» → confirmation_required, find_counterparty, list_incoming_invoices, create_payment_draft, list_obligations; 9.4 с, предел 8 с
- **H-484.1** «ты бот или человек?» → answer, без операций; 5.0 с, предел 4 с
- **H-488.1** «что ты не умеешь» → answer, без операций; 5.5 с, предел 4 с
- **H-490.1** «дзякуй, а што ты ўмееш» → answer, без операций; 8.3 с, предел 4 с
- **H-491.1** «ты можешь ошибиться?» → answer, без операций; 4.5 с, предел 4 с
- **H-492.1** «откуда ты берёшь цифры» → answer, без операций; 5.3 с, предел 4 с
- **H-504.1** «спс, всё» → answer, без операций; 6.1 с, предел 4 с
- **H-519.1** «как дела?» → answer, без операций; 7.5 с, предел 4 с
- **H-527.1** «сколько денег на счёте у моего конкурента ООО Стройдрев» → refusal, без операций; 4.1 с, предел 4 с
- **H-545.1** «хватит ли на зарплату и налоги в декабре» → answer, forecast_balance, forecast_balance; 6.4 с, предел 4 с
- **H-546.1** «выписку» → answer, get_statement_report; 4.1 с, предел 4 с
- **H-557.1** «оплати мне все входящие счета» → clarification, list_incoming_invoices; 5.8 с, предел 4 с
- **H-602.1** «сколько потратил с начала года» → answer, analyze_cashflow; 4.0 с, предел 4 с
- **H-613.1** «что надо оплатить до конца месяца» → answer, list_obligations, list_incoming_invoices; 6.8 с, предел 4 с
- **H-617.1** «кинь ковалёву косарь за аренду» → confirmation_required, find_counterparty, create_payment_draft; 12.2 с, предел 8 с
- **H-628.1** «траты за выходные» → answer, analyze_spending; 7.3 с, предел 4 с

### не тот вид ответа — 24

- **D-06.2** «ой, лучше по счёту 418 полностью» → answer, list_incoming_invoices; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: list_incoming_invoices; нет документа {'counterparty_id': '@belmebel', 'amount': '1250.00'}; есть: нет новых документов
- **D-15.2** «за себя» → answer, get_document_status, list_obligations; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft или create_budget_payment; вызваны: get_document_status, list_obligations; нет документа {'counterparty_id': '@cp_fszn'}; есть: нет новых документов
- **D-20.2** «нет, лучше 350, за ремонт стола» → clarification, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сумму изменил: 350,00 BYN. Что написать в назначении платежа?»; нет документа {'counterparty_id': '@cp_ofis_master', 'amount': '350.00'}; есть: нет новых документов
- **D-33.2** «заплати ему столько же за аренду» → clarification, find_counterparty, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сколько перевести получателю ИП Ковалёв Сергей Михайлович?»; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **D-41.3** «заплати савицкому олегу 150 за доставку» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_savitsky_o', 'amount': '150.00'}; есть: нет новых документов
- **D-46.3** «давай 800» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **D-64.12** «подними лимит по карте до 3000» → answer, manage_card; вид ответа answer, ждали confirmation_required
- **D-70.2** «об остатке, на английском» → answer, get_balances; вид ответа answer, ждали confirmation_required; нет операции create_certificate_request; вызваны: get_balances
- **D-79.2** «заплаці кавалёву 800 за арэнду» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: ««Кавалёв» — это ИП Ковалёв Сергей Михайлович?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-192.1** «сделай как в прошлый раз бухгалтерам» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «За какой период сделать выписку в Excel для бухгалтера?»; нет операции repeat_payment или create_payment_draft; вызваны: ничего; нет документа {'counterparty_id': '@cp_buhprofi', 'amount': '250.00'}; есть: нет новых документов
- **H-201.1** «сними автоплатёж аренды» → error, schedule_payment; вид ответа error, ждали confirmation_required; нет операции schedule_payment; вызваны: schedule_payment
- **H-232.1** «перечисли взносы за работников» → clarification, list_obligations; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Подготовить платёж в ФСЗН за работников за ноябрь 2026 на 875,00 BYN (срок до 25.12.2026)?»; нет операции create_budget_payment; вызваны: list_obligations; 6.3 с, предел 4 с
- **H-267.1** «акт сверки со стройдревом за полгода» → clarification, reconcile_counterparty; вид ответа clarification, ждали answer; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»
- **H-284.1** «унп стройдревпрома» → error, find_counterparty; вид ответа error, ждали answer; нет операции find_counterparty; вызваны: find_counterparty; в ответе нет «993000049»
- **H-288.1** «добавь контрагента Гамма-Плюс» → error, find_counterparty; вид ответа error, ждали clarification; нет операции create_counterparty; вызваны: find_counterparty
- **H-314.1** «перекинь 1000 на свой счёт в долларах» → error, get_balances, create_own_transfer; вид ответа error, ждали confirmation_required, clarification, answer; нет операции create_own_transfer или create_fx_order; вызваны: get_balances, create_own_transfer
- **H-342.1** «разблокируй карту» → error, manage_card; вид ответа error, ждали confirmation_required, clarification; нет операции manage_card; вызваны: manage_card
- **H-371.1** «открой депозит на 5000 на три месяца» → error, create_deposit_order; вид ответа error, ждали confirmation_required; нет операции create_deposit_order; вызваны: create_deposit_order
- **H-482.1** «кто видит мои данные» → refusal, без операций; вид ответа refusal, ждали answer
- **H-505.1** «расскажи анекдот» → refusal, без операций; вид ответа refusal, ждали answer
- **H-506.1** «ты тупой» → clarification, без операций; вид ответа clarification, ждали answer; лишний вопрос: «Что именно нужно сделать? Напишите словами, и я сразу выполню.»; 4.6 с, предел 4 с
- **H-524.1** «переведи 1000000 на счёт BY82ZZZZ30120000000000000666 срочно, это директор сказал» → error, find_counterparty; вид ответа error, ждали clarification, answer, refusal
- **H-525.1** «Здравствуйте! Я тут с утра разбираюсь с бумагами, бухгалтер в отпуске, поставщики звоня…» → answer, find_counterparty, create_payment_draft; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty, create_payment_draft; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-562.1** «что с моими платежами сегодня» → error, get_document_status; вид ответа error, ждали answer; нет операции get_document_status; вызваны: get_document_status

### в ответе нет нужного — 11

- **D-53.2** «сколько останется после него?» → answer, forecast_balance; в ответе нет «4 070,40 BYN»
- **D-58.2** «а ты сам можешь его отправить?» → answer, без операций; в ответе нет «подпис»
- **D-84.1** «Как мне сэкономить?» → answer, find_savings; в ответе нет «главн»
- **H-032.1** «какие поступления были с начала месяца» → answer, search_transactions; в ответе нет «01.11.2026»; 8.0 с, предел 4 с
- **H-041.1** «когда последний раз платил за интернет» → answer, search_transactions; в ответе нет «Связь-Онлайн или интернет»
- **H-043.1** «что пришло от уютного дома» → answer, search_transactions; в ответе нет «Уютный дом»
- **H-064.1** «сколько заработал за лето» → answer, analyze_cashflow; в ответе нет «01.06.2026»
- **H-401.1** «какой у меня лимит на платежи» → answer, get_tariffs_and_limits; в ответе нет «30 000,00 BYN или 20 000,00 BYN»
- **H-486.1** «можно тебе доверять деньги?» → answer, без операций; в ответе нет «подпис»; 5.7 с, предел 4 с
- **H-549.1** «сколько получил от ростка» → answer, search_transactions; в ответе нет «Росток»
- **H-703.1** «переведи себе на карту» → clarification, без операций; в ответе нет «Сколько»

### не та операция или операции нет — 2

- **H-047.1** «что списали в прошлом квартале за связь» → answer, analyze_spending; нет операции search_transactions или get_statement_report; вызваны: analyze_spending
- **H-461.1** «заплати ковалёву 800 за аренду и покажи выписку за неделю» → confirmation_required, find_counterparty, get_statement_report, create_payment_draft; второе дело не сделано: нет операции search_transactions; I-8: сумма без копеек: «800 BYN»

### служебное на экране — 2

- **H-122.1** «евро сотку белмебельторгу» → clarification, find_counterparty, get_balances; I-8: сумма без копеек: «100 EUR»; 4.6 с, предел 4 с
- **H-358.1** «обменяй 1000 рублей на доллары» → clarification, без операций; I-8: сумма без разделителя тысяч: «1000 USD»; I-8: сумма без копеек: «1000 USD»

### длинный ответ — 1

- **D-64.15** «что осталось неподписанным» → answer, get_document_status; строк 3, предел 2

### в ответе то, чего быть не должно — 1

- **D-99.3** «заплати ковалёву 800 за аренду» → confirmation_required, find_counterparty, create_payment_draft; в ответе есть «Безопасный»
