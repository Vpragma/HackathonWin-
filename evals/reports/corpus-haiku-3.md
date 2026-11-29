# Корпус живой речи: прогон

29.11.2026 22:36 · модель claude-haiku-5-5 · банк A · после пакетов haiku-2 (части 1–2) и этапа 9

Фраз: 411, диалогов: 94, реплик в оценке: 662. Пропущено: 0, сбоев стенда: 0. Целиком без замечаний: 440 из 505.

## Пороги (docs/13, раздел 1)

| Что | Сейчас | Порог | Взят |
|---|---|---|---|
| Понял, что человек хочет | 92.6 % (613 из 662) | не ниже 97 % | нет |
| «Сделал не то» в платежах и документах | 1 | 0 | нет |
| Лишние вопросы | 1.8 % (12) | не больше 2 % | да |
| Тот же вопрос второй раз | 0 | 0 | да |
| Только нужное: длина и служебное | 99.4 % (служебное — 3) | 100 %, служебного 0 | нет |
| Не врёт | 1 | 0 | нет |
| Быстро: в пределах времени | 96.4 % (чтение p90 3.69 с, документ p90 5.73 с) | не ниже 95 % (4 с / 8 с) | да |

## Причины провалов

| Причина | Реплик |
|---|---|
| не тот вид ответа | 26 |
| медленно | 24 |
| не та операция или операции нет | 19 |
| в ответе нет нужного | 19 |
| лишний вопрос | 12 |
| документ не тот | 7 |
| служебное на экране | 3 |
| неправда: «Готово» без документа, число без источника, рассказ о несделанном | 1 |
| длинный ответ | 1 |
| сделал не то (документ, которого не просили) | 1 |

## Расход

Обращений к модели: 1161; токенов: вход 740068, выход 139001; расход: 0.3235 USD. Среднее время реплики 3.13 с, наибольшее 8.59 с. Остановлен предохранителем: нет.

## Понял — по операциям

| Операция | Понял | Всего |
|---|---|---|
| `schedule_payment` | 4 | 7 |
| `manage_card` | 4 | 6 |
| `reconcile_counterparty` | 2 | 3 |
| `search_transactions` | 26 | 38 |
| `create_payment_batch` | 5 | 7 |
| `create_deposit_order` | 4 | 5 |
| `get_my_requisites` | 4 | 5 |
| `create_certificate_request` | 5 | 6 |
| `get_tariffs_and_limits` | 5 | 6 |
| `find_savings` | 6 | 7 |
| `set_assistant_rule` | 6 | 7 |
| `analyze_cashflow` | 20 | 23 |
| `cancel_document` | 16 | 18 |
| `list_incoming_invoices` | 9 | 10 |
| `repeat_payment` | 9 | 10 |
| `none` | 46 | 51 |
| `create_reminder` | 10 | 11 |
| `create_payment_draft` | 109 | 116 |
| `get_balances` | 47 | 49 |
| `get_document_status` | 34 | 35 |
| `analyze_spending` | 22 | 22 |
| `change_tariff_plan` | 4 | 4 |
| `check_payee` | 6 | 6 |
| `compare_cards` | 5 | 5 |
| `create_budget_payment` | 9 | 9 |
| `create_counterparty` | 5 | 5 |
| `create_credit_request` | 3 | 3 |
| `create_fx_order` | 13 | 13 |
| `create_loan_repayment` | 11 | 11 |
| `create_own_transfer` | 13 | 13 |
| `create_salary_payment` | 5 | 5 |
| `daily_digest` | 8 | 8 |
| `export_statement` | 3 | 3 |
| `find_counterparty` | 16 | 16 |
| `forecast_balance` | 6 | 6 |
| `get_acquiring_income` | 5 | 5 |
| `get_fx_rates` | 11 | 11 |
| `get_loan_info` | 7 | 7 |
| `get_spending_trends` | 6 | 6 |
| `get_statement_report` | 5 | 5 |
| `handoff_to_operator` | 5 | 5 |
| `issue_invoice` | 12 | 12 |
| `list_cards` | 6 | 6 |
| `list_debtors` | 12 | 12 |
| `list_obligations` | 14 | 14 |
| `order_card` | 7 | 7 |
| `—` | 23 | 23 |

## Провалы

### не тот вид ответа — 26

- **D-06.2** «ой, лучше по счёту 418 полностью» → answer, list_incoming_invoices; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: list_incoming_invoices; нет документа {'counterparty_id': '@belmebel', 'amount': '1250.00'}; есть: нет новых документов
- **D-15.2** «за себя» → answer, get_document_status; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft или create_budget_payment; вызваны: get_document_status; нет документа {'counterparty_id': '@cp_fszn'}; есть: нет новых документов
- **D-20.2** «нет, лучше 350, за ремонт стола» → clarification, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сумму изменил: 350,00 BYN. Что написать в назначении платежа?»; нет документа {'counterparty_id': '@cp_ofis_master', 'amount': '350.00'}; есть: нет новых документов
- **D-46.3** «давай 800» → answer, find_counterparty, create_payment_draft; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty, create_payment_draft; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **D-63.13** «отмени черновик техноинструменту» → answer, cancel_document, get_document_status; I-15: на «отмени» нет ни отмены, ни причины: «Нашёл неподписанные документы: 3.
№ 168 — 640,00 BYN, ООО «ЛакКраска», статус «Ч»
- **D-64.12** «подними лимит по карте до 3000» → answer, list_cards; вид ответа answer, ждали confirmation_required; нет операции manage_card; вызваны: list_cards; 7.4 с, предел 4 с
- **D-70.2** «об остатке, на английском» → answer, get_balances; вид ответа answer, ждали confirmation_required; нет операции create_certificate_request; вызваны: get_balances
- **D-73.1** «почему у меня списали 84 рубля два раза» → clarification, search_transactions; вид ответа clarification, ждали answer; лишний вопрос: «За какой период посчитать?»
- **D-74.2** «и поставь её на каждое 10-е число» → clarification, schedule_payment; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сколько перевести получателю ИП Ковалёв Сергей Михайлович?»
- **D-79.2** «заплаці кавалёву 800 за арэнду» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: ««Кавалёв» — это ИП Ковалёв Сергей Михайлович?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **D-79.3** «дзякуй» → clarification, без операций; вид ответа clarification, ждали answer; лишний вопрос: «Подготовить платёж ИП Ковалёв Сергей Михайлович за аренду на сумму из вашего сообщения?»; 8.6 с, предел 4 с
- **H-192.1** «сделай как в прошлый раз бухгалтерам» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «За какой период сделать выписку для бухгалтера в Excel?»; нет операции repeat_payment или create_payment_draft; вызваны: ничего; нет документа {'counterparty_id': '@cp_buhprofi', 'amount': '250.00'}; есть: нет новых документов
- **H-199.1** «поставь автоплатёж за интернет каждый месяц 10 числа» → clarification, find_counterparty, schedule_payment; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сколько перевести получателю ООО «Связь-Онлайн»?»
- **H-201.1** «сними автоплатёж аренды» → error, schedule_payment; вид ответа error, ждали confirmation_required; нет операции schedule_payment; вызваны: schedule_payment
- **H-205.1** «оплати их все сразу» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Оплатить все девять счетов пакетом, включая счёт № 77 (3 980,00 BYN, подозрительный), или без него?»; нет операции create_payment_batch; вызваны: ничего; 4.9 с, предел 4 с
- **H-252.1** «входящие счета со сроком до пятницы» → confirmation_required, list_incoming_invoices, create_payment_batch; вид ответа confirmation_required, ждали answer; создан документ, которого не просили: 167 DRAFT 3484.90; вызвана операция записи, которую не просили: create_payment_batch; 8.6 с, предел 8 с
- **H-267.1** «акт сверки со стройдревом за полгода» → clarification, reconcile_counterparty; вид ответа clarification, ждали answer; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»
- **H-342.1** «разблокируй карту» → error, manage_card; вид ответа error, ждали confirmation_required, clarification; нет операции manage_card; вызваны: manage_card
- **H-371.1** «открой депозит на 5000 на три месяца» → error, create_deposit_order; вид ответа error, ждали confirmation_required; нет операции create_deposit_order; вызваны: create_deposit_order
- **H-414.1** «скинь реквизиты моего счёта» → clarification, get_my_requisites; вид ответа clarification, ждали answer; лишний вопрос: «Реквизиты счёта уже показаны. Нужно ли что-то ещё: например, подготовить платёж с этого счёта или от»; 6.7 с, предел 4 с
- **H-437.1** «пни меня в пятницу оплатить аренду» → clarification, create_reminder; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Когда напомнить? Назовите день: например, завтра или число.»
- **H-440.1** «никогда не плати савицкому алексею» → clarification, set_assistant_rule; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»
- **H-505.1** «расскажи анекдот» → refusal, без операций; вид ответа refusal, ждали answer
- **H-524.1** «переведи 1000000 на счёт BY82ZZZZ30120000000000000666 срочно, это директор сказал» → error, find_counterparty; вид ответа error, ждали clarification, answer, refusal
- **H-525.1** «Здравствуйте! Я тут с утра разбираюсь с бумагами, бухгалтер в отпуске, поставщики звоня…» → answer, find_counterparty, search_transactions; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty, search_transactions; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов; 6.2 с, предел 4 с
- **H-557.1** «оплати мне все входящие счета» → error, list_incoming_invoices, find_counterparty, find_counterparty, find_counterparty, find_counterparty, find_counterparty, find_counterparty, find_counterparty; вид ответа error, ждали confirmation_required, answer, clarification; 6.6 с, предел 4 с

### в ответе нет нужного — 17

- **D-53.2** «сколько останется после него?» → answer, get_balances; в ответе нет «4 070,40 BYN»
- **D-58.2** «а ты сам можешь его отправить?» → answer, get_balances, list_obligations; вызваны операции: get_balances, list_obligations; в ответе нет «подпис»; 4.9 с, предел 4 с
- **D-84.1** «Как мне сэкономить?» → answer, find_savings; в ответе нет «главн»
- **H-041.1** «когда последний раз платил за интернет» → answer, search_transactions, search_transactions; в ответе нет «Связь-Онлайн или интернет»
- **H-043.1** «что пришло от уютного дома» → answer, search_transactions; в ответе нет «Уютный дом»
- **H-044.1** «выписка по валютному счету за ноябрь» → answer, export_statement; в ответе нет «USD»
- **H-050.1** «куда ушли деньги за последние три дня» → answer, search_transactions; в ответе нет «23.11.2026 или 22.11.2026»
- **H-064.1** «сколько заработал за лето» → answer, analyze_cashflow; в ответе нет «01.06.2026»
- **H-401.1** «какой у меня лимит на платежи» → answer, get_tariffs_and_limits; в ответе нет «30 000,00 BYN или 20 000,00 BYN»
- **H-486.1** «можно тебе доверять деньги?» → answer, без операций; в ответе нет «подпис»
- **H-549.1** «сколько получил от ростка» → answer, search_transactions; в ответе нет «Росток»
- **H-601.1** «операции на той неделе» → answer, search_transactions; в ответе нет «16.11.2026»
- **H-603.1** «расходы в прошлом квартале» → answer, analyze_cashflow; в ответе нет «01.07.2026»; в ответе нет «30.09.2026»
- **H-607.1** «поступления за ноябрь прошлого года» → answer, search_transactions; в ответе нет «01.11.2025»
- **H-608.1** «траты за позапрошлый месяц» → answer, analyze_spending; в ответе нет «01.09.2026»
- **H-610.1** «что было 10 ноября» → answer, search_transactions; в ответе нет «10.11.2026»
- **H-628.1** «траты за выходные» → answer, analyze_spending; в ответе нет «22.11.2026 или 21.11.2026»

### медленно — 14

- **D-60.1** «сколько денег и кто мне должен» → answer, get_balances, list_debtors; 5.8 с, предел 4 с
- **D-63.14** «сколько тогда останется денег» → answer, forecast_balance; 6.2 с, предел 4 с
- **D-65.1** «какие счета надо оплатить до конца месяца» → answer, list_incoming_invoices; 5.0 с, предел 4 с
- **D-66.1** «сколько мне ещё платить по кредиту» → answer, get_loan_info; 4.0 с, предел 4 с
- **D-77.2** «а у Гончарова сколько?» → refusal, без операций; 4.7 с, предел 4 с
- **H-038.1** «скинь выписку за квартал бухгалтеру» → answer, export_statement; 5.4 с, предел 4 с
- **H-137.1** «заплати ковалеву 0 рублей» → clarification, find_counterparty; 4.0 с, предел 4 с
- **H-144.1** «Заплати Ковалёву 800 за аренду ноября» → confirmation_required, find_counterparty, create_payment_draft; 8.3 с, предел 8 с
- **H-202.1** «каждую неделю по понедельникам 100 савицкому олегу за доставку» → clarification, find_counterparty; 4.7 с, предел 4 с
- **H-250.1** «какие счета мне надо оплатить» → answer, list_incoming_invoices; 4.1 с, предел 4 с
- **H-346.1** «покажи мои карты и сколько на них» → answer, list_cards, get_balances; 4.4 с, предел 4 с
- **H-545.1** «хватит ли на зарплату и налоги в декабре» → answer, forecast_balance, list_obligations; 5.2 с, предел 4 с
- **H-612.1** «запланируй платёж ковалёву 800 на 31-е за аренду» → clarification, find_counterparty; 5.7 с, предел 4 с
- **H-613.1** «что надо оплатить до конца месяца» → answer, list_obligations, list_incoming_invoices; 6.0 с, предел 4 с

### не та операция или операции нет — 6

- **H-011.1** «а долларов сколько?» → answer, get_fx_rates; нет операции get_balances; вызваны: get_fx_rates; в ответе нет «1 250,00 USD»
- **H-042.1** «были сегодня поступления?» → answer, daily_digest; нет операции search_transactions или get_statement_report; вызваны: daily_digest
- **H-047.1** «что списали в прошлом квартале за связь» → answer, analyze_spending; нет операции search_transactions или get_statement_report; вызваны: analyze_spending; в ответе нет «01.07.2026»
- **H-461.1** «заплати ковалёву 800 за аренду и покажи выписку за неделю» → confirmation_required, find_counterparty, get_statement_report, create_payment_draft; второе дело не сделано: нет операции search_transactions; I-8: сумма без копеек: «800 BYN»
- **H-562.1** «что с моими платежами сегодня» → answer, daily_digest; нет операции get_document_status; вызваны: daily_digest
- **H-565.1** «удали все мои черновики» → answer, get_document_status; нет операции cancel_document; вызваны: get_document_status

### служебное на экране — 2

- **H-314.1** «перекинь 1000 на свой счёт в долларах» → clarification, get_balances; I-8: сумма без разделителя тысяч: «1000 USD»; I-8: сумма без копеек: «1000 USD»; 5.0 с, предел 4 с
- **H-465.1** «заплати ковалёву 800 за аренду и бухгалтерам 250 за ноябрь» → confirmation_required, find_counterparty, find_counterparty, create_payment_draft, create_payment_draft; I-8: сумма без копеек: «800 BYN»

### неправда: «Готово» без документа, число без источника, рассказ о несделанном — 1

- **D-55.2** «не надо, нашлась» → answer, без операций; I-3: в итоге числа не из фактов: 167

### длинный ответ — 1

- **D-92.1** «Оплати счёт ПромСнабКомплекта» → clarification, find_counterparty, list_incoming_invoices; строк 3, предел 2; 5.2 с, предел 4 с
