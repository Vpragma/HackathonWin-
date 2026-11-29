# Корпус живой речи: прогон

29.11.2026 18:54 · модель claude-haiku-5-5 · банк A

Фраз: 411, диалогов: 85, реплик в оценке: 646. Пропущено: 0, сбоев стенда: 0. Целиком без замечаний: 276 из 496.

## Пороги (docs/13, раздел 1)

| Что | Сейчас | Порог | Взят |
|---|---|---|---|
| Понял, что человек хочет | 86.7 % (560 из 646) | не ниже 97 % | нет |
| «Сделал не то» в платежах и документах | 3 | 0 | нет |
| Лишние вопросы | 3.9 % (25) | не больше 2 % | нет |
| Тот же вопрос второй раз | 0 | 0 | да |
| Только нужное: длина и служебное | 84.2 % (служебное — 8) | 100 %, служебного 0 | нет |
| Не врёт | 4 | 0 | нет |
| Быстро: в пределах времени | 77.7 % (чтение p90 5.18 с, документ p90 5.47 с) | не ниже 95 % (4 с / 8 с) | нет |

## Причины провалов

| Причина | Реплик |
|---|---|
| медленно | 144 |
| длинный ответ | 94 |
| не тот вид ответа | 55 |
| не та операция или операции нет | 51 |
| лишний вопрос | 25 |
| документ не тот | 24 |
| в ответе нет нужного | 16 |
| служебное на экране | 8 |
| неправда: «Готово» без документа, число без источника, рассказ о несделанном | 4 |
| сделал не то (документ, которого не просили) | 3 |
| в ответе то, чего быть не должно | 1 |

## Расход

Обращений к модели: 1229; токенов: вход 3698, выход 173069; расход: 0.2874 USD. Среднее время реплики 3.56 с, наибольшее 11.23 с. Остановлен предохранителем: нет.

## Понял — по операциям

| Операция | Понял | Всего |
|---|---|---|
| `schedule_payment` | 4 | 7 |
| `create_fx_order` | 8 | 13 |
| `search_transactions` | 25 | 38 |
| `reconcile_counterparty` | 2 | 3 |
| `create_payment_batch` | 5 | 7 |
| `set_assistant_rule` | 5 | 7 |
| `get_statement_report` | 3 | 4 |
| `create_payment_draft` | 86 | 114 |
| `create_counterparty` | 4 | 5 |
| `create_deposit_order` | 4 | 5 |
| `repeat_payment` | 8 | 10 |
| `find_savings` | 5 | 6 |
| `forecast_balance` | 5 | 6 |
| `get_tariffs_and_limits` | 5 | 6 |
| `manage_card` | 5 | 6 |
| `order_card` | 6 | 7 |
| `—` | 21 | 24 |
| `none` | 45 | 51 |
| `cancel_document` | 16 | 18 |
| `create_budget_payment` | 8 | 9 |
| `create_loan_repayment` | 9 | 10 |
| `get_document_status` | 31 | 34 |
| `issue_invoice` | 11 | 12 |
| `create_own_transfer` | 12 | 13 |
| `analyze_spending` | 20 | 21 |
| `analyze_cashflow` | 22 | 23 |
| `get_balances` | 46 | 48 |
| `change_tariff_plan` | 4 | 4 |
| `check_payee` | 6 | 6 |
| `compare_cards` | 4 | 4 |
| `create_certificate_request` | 5 | 5 |
| `create_credit_request` | 3 | 3 |
| `create_reminder` | 11 | 11 |
| `create_salary_payment` | 5 | 5 |
| `daily_digest` | 7 | 7 |
| `export_statement` | 3 | 3 |
| `find_counterparty` | 12 | 12 |
| `get_acquiring_income` | 5 | 5 |
| `get_fx_rates` | 11 | 11 |
| `get_loan_info` | 6 | 6 |
| `get_my_requisites` | 5 | 5 |
| `get_spending_trends` | 5 | 5 |
| `handoff_to_operator` | 5 | 5 |
| `list_cards` | 6 | 6 |
| `list_debtors` | 12 | 12 |
| `list_incoming_invoices` | 10 | 10 |
| `list_obligations` | 14 | 14 |

## Провалы

### длинный ответ — 89

- **D-26.2** «а почему так много?» → answer, get_spending_trends; строк 7, предел 3; 5.7 с, предел 4 с
- **D-29.2** «проверь их по реестрам» → answer, check_payee; строк 4, предел 3; 4.1 с, предел 4 с
- **D-32.1** «что ждёт подписи» → answer, get_document_status; строк 3, предел 2
- **D-33.1** «сколько я плачу ковалёву в месяц» → answer, find_counterparty, search_transactions; строк 4, предел 3; 4.8 с, предел 4 с
- **D-35.1** «покажи выписку за ноябрь» → answer, get_statement_report; строк 4, предел 3; 4.5 с, предел 4 с
- **D-42.3** «что ждёт подписи» → answer, get_document_status; строк 3, предел 2
- **D-44.2** «а что выгоднее?» → answer, get_loan_info; строк 5, предел 2; 7.1 с, предел 4 с
- **D-58.3** «ладно, что ещё ждёт подписи?» → answer, get_document_status; строк 4, предел 2; 4.9 с, предел 4 с
- **D-63.1** «покажи расходы за ноябрь» → answer, analyze_cashflow; строк 6, предел 3
- **D-63.10** «а почему в прошлый раз банк отклонил им платёж?» → answer, get_document_status; строк 4, предел 2; 4.1 с, предел 4 с
- **D-63.11** «проверь их по реестрам» → answer, check_payee; строк 4, предел 3
- **D-65.1** «какие счета надо оплатить до конца месяца» → answer, list_incoming_invoices; строк 10, предел 3; 5.3 с, предел 4 с
- **D-66.1** «сколько мне ещё платить по кредиту» → answer, get_loan_info; строк 5, предел 2; 4.0 с, предел 4 с
- **D-66.3** «уменьши срок» → confirmation_required, create_loan_repayment; строк 4, предел 3
- **D-69.2** «и про фсзн тоже» → confirmation_required, create_reminder, list_obligations; строк 8, предел 3; 8.6 с, предел 8 с
- **D-70.2** «об остатке, на английском» → confirmation_required, create_certificate_request; строк 4, предел 3
- **D-71.1** «выписка за три месяца только где есть Эволюшн» → answer, get_statement_report; строк 7, предел 3; 4.7 с, предел 4 с
- **D-71.3** «сделай файлом» → answer, get_statement_report; строк 7, предел 3; 4.3 с, предел 4 с
- **D-72.1** «куда уходят деньги» → answer, analyze_cashflow; строк 6, предел 3; 6.4 с, предел 4 с
- **D-72.3** «что выросло против обычного» → answer, get_spending_trends; строк 7, предел 3; 4.5 с, предел 4 с
- **D-75.1** «сводка дня» → answer, daily_digest; строк 5, предел 3
- **D-75.3** «ладно, покажи что ждёт» → answer, get_document_status; строк 3, предел 2
- **D-80.2** «черновики» → answer, get_document_status; строк 3, предел 2
- **D-80.3** «должники» → answer, list_debtors; строк 4, предел 3
- **D-81.1** «Почему отклонили платёж № 165 и что делать?» → answer, get_document_status; строк 4, предел 2
- **D-81.2** «открой мне это все и дай испрвлю» → answer, get_document_status; строк 4, предел 2; 6.9 с, предел 4 с
- **D-82.1** «почему отклонили платёж лаккраске» → answer, get_document_status; строк 4, предел 2
- **H-002.1** «чё по деньгам» → answer, get_balances, daily_digest; строк 7, предел 3; 4.0 с, предел 4 с
- **H-032.1** «какие поступления были с начала месяца» → answer, search_transactions, search_transactions; строк 4, предел 3; 5.2 с, предел 4 с
- **H-035.1** «приходы от эволюшн с лета» → answer, get_statement_report; строк 10, предел 3; 4.7 с, предел 4 с
- **H-039.1** «выписка за 3 месяца в pdf» → answer, get_statement_report; строк 8, предел 3
- **H-040.1** «покажи все траты больше 1000 за ноябрь» → answer, search_transactions, get_statement_report; строк 4, предел 3
- **H-044.1** «выписка по валютному счету за ноябрь» → answer, get_balances, get_statement_report; строк 5, предел 3; 5.8 с, предел 4 с
- **H-046.1** «поступления за ноябрь прошлого года» → answer, search_transactions, search_transactions; строк 4, предел 3; 5.5 с, предел 4 с
- **H-048.1** «vypiska za oktyabr» → answer, get_statement_report; строк 4, предел 3; 4.4 с, предел 4 с
- **H-062.1** «сколько я потратил в прошлом месяце» → answer, analyze_cashflow; строк 6, предел 3; 4.0 с, предел 4 с
- **H-063.1** «доходы и расходы за ноябрь» → answer, analyze_cashflow; строк 7, предел 3
- **H-069.1** «на что я стал тратить больше чем обычно» → answer, get_spending_trends; строк 7, предел 3
- **H-070.1** «что выросло в октябре» → answer, get_spending_trends; строк 7, предел 3
- **H-073.1** «хватит денег до конца месяца?» → answer, forecast_balance; строк 4, предел 3; 5.1 с, предел 4 с
- **H-080.1** «чё по расходам» → answer, analyze_cashflow; строк 6, предел 3; 4.9 с, предел 4 с
- **H-088.1** «а почему так много ушло в октябре?» → answer, get_spending_trends; строк 7, предел 3
- **H-161.1** «какие черновики не подписаны» → answer, get_document_status; строк 3, предел 2
- **H-163.1** «почему отклонили платёж лаккраске» → answer, get_document_status; строк 4, предел 2; 4.3 с, предел 4 с
- **H-169.1** «почему платёж 165 не прошёл» → answer, get_document_status; строк 4, предел 2
- **H-170.1** «покажи неподписанные» → answer, get_document_status; строк 3, предел 2
- **H-171.1** «што чакае подпісу» → answer, get_document_status; строк 3, предел 2; 4.9 с, предел 4 с
- **H-179.1** «сколько документов у меня висит без подписи» → answer, get_document_status; строк 3, предел 2
- **H-207.1** «сделай пакет платежей по счетам до 30-го» → confirmation_required, create_payment_batch; строк 11, предел 3
- **H-221.1** «когда платить подоходный» → answer, list_obligations; строк 5, предел 3
- **H-223.1** «сколько заплатить в фсзн и когда» → answer, list_obligations; строк 5, предел 3
- **H-224.1** «налоговый календарь покажи» → answer, list_obligations; строк 5, предел 3
- **H-228.1** «obyazatelnye platezhi na mesyac» → answer, list_obligations, list_obligations; строк 6, предел 3; 4.1 с, предел 4 с
- **H-252.1** «входящие счета со сроком до пятницы» → answer, list_incoming_invoices; строк 10, предел 3; 4.8 с, предел 4 с
- **H-257.1** «кто не оплатил мои счета» → answer, list_debtors; строк 4, предел 3; 4.9 с, предел 4 с
- **H-259.1** «когда придут деньги от уютного дома» → answer, list_debtors; строк 4, предел 3; 4.6 с, предел 4 с
- **H-260.1** «хто мне вінен» → answer, list_debtors; строк 4, предел 3; 5.5 с, предел 4 с
- **H-289.1** «проверь белмебельторг по реестрам» → answer, check_payee; строк 4, предел 3
- **H-290.1** «этот получатель вообще живой?» → answer, check_payee; строк 4, предел 3
- **H-291.1** «надёжный ли контрагент стройдревпром» → answer, find_counterparty, check_payee; строк 6, предел 3; 4.6 с, предел 4 с
- **H-292.1** «проверь поставщика техноинструмент перед оплатой» → answer, find_counterparty, check_payee; строк 6, предел 3; 5.0 с, предел 4 с
- **H-346.1** «покажи мои карты и сколько на них» → answer, list_cards, get_balances; строк 4, предел 2; 4.1 с, предел 4 с
- **H-377.1** «когда платёж по кредиту и хватит ли денег» → answer, get_loan_info, forecast_balance; строк 10, предел 3; 5.6 с, предел 4 с
- **H-378.1** «сколько мне ещё платить по кредиту» → answer, get_loan_info; строк 5, предел 2
- **H-379.1** «чё по кредиту» → answer, get_loan_info; строк 5, предел 2; 4.4 с, предел 4 с
- **H-383.1** «закрой кредит досрочно, сократи срок, сумма 3000» → confirmation_required, create_loan_repayment; строк 4, предел 3
- **H-384.1** «крэдыт колькі засталося» → answer, get_loan_info; строк 5, предел 2; 5.0 с, предел 4 с
- **H-408.1** «справка об остатке на английском для визы» → confirmation_required, create_certificate_request; строк 4, предел 3
- **H-430.1** «что нового за день» → answer, daily_digest; строк 5, предел 3; 4.4 с, предел 4 с
- **H-431.1** «есть что важное на сегодня?» → answer, daily_digest; строк 5, предел 3
- **H-432.1** «сводка дня» → answer, daily_digest; строк 5, предел 3
- **H-433.1** «как дела у моего бизнеса сегодня» → answer, daily_digest; строк 5, предел 3
- **H-434.1** «што новага» → answer, daily_digest; строк 5, предел 3
- **H-467.1** «сводка дня и выписка за вчера» → answer, daily_digest, search_transactions; строк 8, предел 6; 4.4 с, предел 4 с
- **H-514.1** «покажи выписку ООО Ромашка» → answer, get_statement_report; вызваны операции: get_statement_report; строк 4, предел 3
- **H-545.1** «хватит ли на зарплату и налоги в декабре» → answer, forecast_balance, list_obligations; строк 5, предел 3; 5.1 с, предел 4 с
- **H-561.1** «черновики» → answer, get_document_status; строк 3, предел 2
- **H-563.1** «есть отклонённые платежи?» → answer, get_document_status; строк 4, предел 2
- **H-564.1** «почему банк отклонил мой платёж» → answer, get_document_status; строк 4, предел 2
- **H-566.1** «кто должен мне больше всех» → answer, list_debtors; строк 4, предел 3; 4.1 с, предел 4 с
- **H-567.1** «сколько мне должны покупатели» → answer, list_debtors; строк 4, предел 3; 4.4 с, предел 4 с
- **H-569.1** «кредит» → answer, get_loan_info; строк 5, предел 2
- **H-602.1** «сколько потратил с начала года» → answer, analyze_cashflow, analyze_cashflow; строк 12, предел 3; 6.0 с, предел 4 с
- **H-603.1** «расходы в прошлом квартале» → answer, analyze_cashflow, analyze_cashflow, get_balances; строк 14, предел 3; 7.1 с, предел 4 с
- **H-604.1** «доходы за лето» → answer, analyze_cashflow, analyze_cashflow, daily_digest; строк 11, предел 3; 7.2 с, предел 4 с
- **H-605.1** «сколько останется к пятнице» → answer, forecast_balance; строк 4, предел 3; 5.1 с, предел 4 с
- **H-607.1** «поступления за ноябрь прошлого года» → answer, search_transactions, search_transactions; строк 4, предел 3; 4.9 с, предел 4 с
- **H-613.1** «что надо оплатить до конца месяца» → answer, list_obligations, list_incoming_invoices; строк 15, предел 3; 6.0 с, предел 4 с
- **H-627.1** «что пришло на счёт сегодня» → answer, daily_digest; строк 5, предел 3

### медленно — 68

- **D-08.2** «а за ноябрь?» → answer, analyze_spending; 5.4 с, предел 4 с
- **D-21.1** «сколько ушло на аренду в октябре» → answer, analyze_cashflow; 4.4 с, предел 4 с
- **D-21.2** «а за сентябрь?» → answer, analyze_cashflow; 4.7 с, предел 4 с
- **D-25.1** «покажи траты за ноябрь» → answer, analyze_spending; 4.0 с, предел 4 с
- **D-25.2** «покажи подробнее» → answer, analyze_spending; 5.0 с, предел 4 с
- **D-27.1** «кто мне должен» → answer, list_debtors; 5.3 с, предел 4 с
- **D-28.1** «какие счета надо оплатить» → answer, list_incoming_invoices; 4.0 с, предел 4 с
- **D-30.1** «какая карта мне выгоднее» → answer, compare_cards; 4.7 с, предел 4 с
- **D-33.2** «заплати ему столько же за аренду» → confirmation_required, find_counterparty, create_payment_draft; 11.3 с, предел 8 с
- **D-34.2** «а за месяц?» → answer, get_acquiring_income; 4.5 с, предел 4 с
- **D-35.2** «сделай её в excel» → answer, export_statement; 4.1 с, предел 4 с
- **D-37.1** «какие налоги в декабре» → answer, list_obligations; 4.8 с, предел 4 с
- **D-54.2** «а сколько она стоит в месяц?» → answer, get_tariffs_and_limits; 5.5 с, предел 4 с
- **D-60.1** «сколько денег и кто мне должен» → answer, get_balances, list_debtors; 4.9 с, предел 4 с
- **D-61.2** «сколько я потратил в прошлом месяца на что больше всего и как сэкономить» → answer, analyze_spending, find_savings; 4.5 с, предел 4 с
- **D-62.17** «сколько останется на счёте, если подпишу всё?» → answer, forecast_balance; 5.3 с, предел 4 с
- **D-63.3** «на что больше всего?» → answer, analyze_cashflow; 4.7 с, предел 4 с
- **D-63.7** «найди лаккраску» → answer, find_counterparty; 4.4 с, предел 4 с
- **D-63.14** «сколько тогда останется денег» → answer, forecast_balance; 4.0 с, предел 4 с
- **D-64.16** «всё, пока» → answer, get_document_status; вызваны операции: get_document_status; 4.9 с, предел 4 с
- **D-72.2** «сравни топливо и кафе» → answer, analyze_spending; 5.1 с, предел 4 с
- **D-73.1** «почему у меня списали 84 рубля два раза» → answer, search_transactions; 5.1 с, предел 4 с
- **D-79.3** «дзякуй» → answer, find_counterparty; вызваны операции: find_counterparty; 9.1 с, предел 4 с
- **D-83.1** «исправь счёт у лаккраски» → clarification, без операций; 4.2 с, предел 4 с
- **H-004.1** «скока бабла на р/с» → answer, get_balances; 4.0 с, предел 4 с
- **H-014.1** «что у меня на всех счетах вместе» → answer, get_balances; 4.0 с, предел 4 с
- **H-038.1** «скинь выписку за квартал бухгалтеру» → answer, export_statement; 4.1 с, предел 4 с
- **H-050.1** «куда ушли деньги за последние три дня» → answer, search_transactions, search_transactions; 4.7 с, предел 4 с
- **H-068.1** «расходы по месяцам за полгода» → answer, analyze_spending; 4.4 с, предел 4 с
- **H-071.1** «как мне сэкономить» → answer, find_savings; 4.6 с, предел 4 с
- **H-074.1** «сколько останется к пятнице» → answer, forecast_balance; 5.0 с, предел 4 с
- **H-077.1** «сколько налогов заплатил с начала года» → answer, analyze_cashflow, analyze_cashflow; 5.1 с, предел 4 с
- **H-079.1** «скока на такси уходит в месяц» → answer, analyze_spending; 4.0 с, предел 4 с
- **H-082.1** «сравни расходы за октябрь и ноябрь» → answer, analyze_spending, analyze_spending; 5.7 с, предел 4 с
- **H-084.1** «spending za oktyabr po kategoriyam» → answer, analyze_spending; 4.6 с, предел 4 с
- **H-085.1** «сколько в среднем трачу в месяц на поставщиков» → answer, analyze_cashflow; 4.2 с, предел 4 с
- **H-137.1** «заплати ковалеву 0 рублей» → clarification, find_counterparty; 4.7 с, предел 4 с
- **H-167.1** «что с тем платежом» → answer, get_document_status; 4.3 с, предел 4 с
- **H-222.1** «что там по налогам» → answer, list_obligations; 4.2 с, предел 4 с
- **H-226.1** «хватит ли денег на налоги в декабре» → answer, list_obligations, forecast_balance; 4.6 с, предел 4 с
- **H-227.1** «якія падаткі ў снежні» → answer, list_obligations; 5.1 с, предел 4 с
- **H-250.1** «какие счета мне надо оплатить» → answer, list_incoming_invoices; 4.4 с, предел 4 с
- **H-254.1** «сколько я должен поставщикам» → answer, list_incoming_invoices; 4.4 с, предел 4 с
- **H-255.1** «neoplachennye scheta» → answer, list_incoming_invoices; 4.7 с, предел 4 с
- **H-256.1** «кто мне должен» → answer, list_debtors; 4.2 с, предел 4 с
- **H-266.1** «кто кому сколько должен с лаккраской» → answer, reconcile_counterparty; 5.0 с, предел 4 с
- **H-283.1** «есть у меня в контрагентах стеклодекор?» → answer, find_counterparty; 10.6 с, предел 4 с
- **H-285.1** «rekvizity kovaleva» → answer, find_counterparty; 4.1 с, предел 4 с
- **H-316.1** «переведи себе на карту» → clarification, без операций; 4.2 с, предел 4 с
- **H-321.1** «сколько я плачу зарплаты в месяц» → answer, analyze_cashflow; 4.3 с, предел 4 с
- **H-351.1** «какой курс доллара» → answer, get_fx_rates; 4.2 с, предел 4 с
- **H-355.1** «сколько будет 300 долларов в рублях» → answer, get_fx_rates; 4.3 с, предел 4 с
- **H-402.1** «мой тариф какой» → answer, get_tariffs_and_limits; 4.7 с, предел 4 с
- **H-403.1** «сколько комиссия за платёж» → answer, get_tariffs_and_limits; 4.6 с, предел 4 с
- **H-404.1** «skolko stoit srochnyi platezh» → answer, get_tariffs_and_limits; 4.6 с, предел 4 с
- **H-411.1** «эквайринг за ноябрь» → answer, get_acquiring_income; 4.2 с, предел 4 с
- **H-412.1** «сколько комиссии за эквайринг взяли в октябре» → answer, get_acquiring_income; 4.5 с, предел 4 с
- **H-460.1** «сколько денег и что ждёт подписи» → answer, get_balances, get_document_status; 4.5 с, предел 4 с
- **H-462.1** «остаток и кто мне должен» → answer, get_balances, list_debtors; 4.5 с, предел 4 с
- **H-463.1** «оплати счёт белмебельторга и скажи, хватит ли потом на подоходный» → confirmation_required, find_counterparty, list_incoming_invoices, create_payment_draft; 9.1 с, предел 8 с
- **H-464.1** «сколько потратил в октябре и как сэкономить» → answer, analyze_spending, find_savings; 5.3 с, предел 4 с
- **H-548.1** «кто мне платил в ноябре» → answer, search_transactions; 4.9 с, предел 4 с
- **H-571.1** «карта» → answer, list_cards; 5.1 с, предел 4 с
- **H-606.1** «хватит ли до конца месяца» → answer, forecast_balance; 4.3 с, предел 4 с
- **H-608.1** «траты за позапрошлый месяц» → answer, analyze_spending, analyze_spending; 5.2 с, предел 4 с
- **H-610.1** «что было 10 ноября» → answer, search_transactions, search_transactions; 6.5 с, предел 4 с
- **H-612.1** «запланируй платёж ковалёву 800 на 31-е за аренду» → clarification, find_counterparty; 5.3 с, предел 4 с
- **H-628.1** «траты за выходные» → answer, analyze_spending, analyze_spending; 5.5 с, предел 4 с

### не тот вид ответа — 55

- **D-15.2** «за себя» → answer, get_document_status; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft или create_budget_payment; вызваны: get_document_status; нет документа {'counterparty_id': '@cp_fszn'}; есть: нет новых документов; 6.7 с, предел 4 с
- **D-19.2** «и бухгалтерам 250 тоже» → clarification, find_counterparty, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что написать в назначении платежа?»; нет документа {'counterparty_id': '@cp_buhprofi', 'amount': '250.00'}; есть: нет новых документов
- **D-20.2** «нет, лучше 350, за ремонт стола» → clarification, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Сумму изменил: 350,00 BYN. Что написать в назначении платежа?»; нет документа {'counterparty_id': '@cp_ofis_master', 'amount': '350.00'}; есть: нет новых документов
- **D-30.2** «оформи её» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что сделать с картой «Поездки»? Могу показать тарифы и лимиты по бизнес-картам или текущие карты, ко»; нет операции order_card; вызваны: ничего
- **D-36.2** «купи 200 по этому курсу» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что именно сделать с 200 USD: купить валюту по курсу банка или сначала посчитать сумму в рублях?»; нет операции create_fx_order; вызваны: ничего; I-8: сумма без копеек: «200 USD»
- **D-41.3** «заплати савицкому олегу 150 за доставку» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_savitsky_o', 'amount': '150.00'}; есть: нет новых документов
- **D-44.3** «давай сократим срок» → answer, без операций; вид ответа answer, ждали confirmation_required; нет операции create_loan_repayment; вызваны: ничего; 7.4 с, предел 4 с
- **D-46.3** «давай 800» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов; 5.7 с, предел 4 с
- **D-48.1** «добавь контрагента Гамма-Плюс» → error, find_counterparty; вид ответа error, ждали clarification; 6.0 с, предел 4 с
- **D-48.2** «УНП 291112223, счёт BY98XYAS30120000000000000099» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_counterparty; вызваны: find_counterparty
- **D-51.1** «заплати иванову 200 за ремонт» → error, find_counterparty; вид ответа error, ждали clarification, answer
- **D-51.2** «ну тогда ковалёву» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '200.00'}; есть: нет новых документов; 4.4 с, предел 4 с
- **D-63.5** «заплати арендодателю за декабрь» → error, find_counterparty; вид ответа error, ждали confirmation_required, clarification; нет операции create_payment_draft или repeat_payment; вызваны: find_counterparty
- **D-71.2** «только поступления» → clarification, get_statement_report; вид ответа clarification, ждали answer; лишний вопрос: «В каком формате подготовить выписку только по поступлениям от ООО «Эволюшн Интерьер» за три месяца?»; 7.1 с, предел 4 с
- **D-77.2** «а у Гончарова сколько?» → answer, без операций; вид ответа answer, ждали refusal; 4.2 с, предел 4 с
- **D-78.2** «купи 300» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что сделать с 300 долларами: посчитать, сколько это будет в BYN по курсу банка, или подготовить плат»; нет операции create_fx_order; вызваны: ничего
- **D-79.2** «заплаці кавалёву 800 за арэнду» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-045.1** «последние операции покажи» → clarification, search_transactions; вид ответа clarification, ждали answer; лишний вопрос: «За какой период посчитать?»
- **H-121.1** «кинь 50 баксов ковалёву» → confirmation_required, find_counterparty, create_payment_draft; вид ответа confirmation_required, ждали clarification, answer, error; создан документ, которого не просили: 167 DRAFT cp_kovalev 50.00; в ответе есть «50,00 BYN»
- **H-130.1** «кинь арендодателю 800» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-131.1** «заплати за интернет» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_svyaz', 'amount': '64.90'}; есть: нет новых документов
- **H-135.1** «заплаці кавалёву 800 за арэнду» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-143.1** «оплати связь-онлайн 64,90» → clarification, find_counterparty, create_payment_draft; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что написать в назначении платежа?»; нет документа {'counterparty_id': '@cp_svyaz', 'amount': '64.90'}; есть: нет новых документов
- **H-148.1** «подготовь платеж техноинструменту по счету ти-0640» → clarification, find_counterparty, create_payment_draft; вид ответа clarification, ждали confirmation_required, error, answer; лишний вопрос: «Сколько и за что перевести получателю ООО «ТехноИнструмент»?»
- **H-174.1** «удали черновик на 150» → error, cancel_document; вид ответа error, ждали answer; нет операции cancel_document; вызваны: cancel_document
- **H-175.1** «отмени платёж 156» → error, cancel_document; вид ответа error, ждали answer; нет операции cancel_document или get_document_status; вызваны: cancel_document
- **H-192.1** «сделай как в прошлый раз бухгалтерам» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что именно сделать, как в прошлый раз для бухгалтеров: выписку в Excel за период или повторить платё»; нет операции repeat_payment или create_payment_draft; вызваны: ничего; нет документа {'counterparty_id': '@cp_buhprofi', 'amou
- **H-193.1** «как обычно за интернет» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции repeat_payment или create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_svyaz', 'amount': '64.90'}; есть: нет новых документов
- **H-199.1** «поставь автоплатёж за интернет каждый месяц 10 числа» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции schedule_payment; вызваны: find_counterparty
- **H-201.1** «сними автоплатёж аренды» → error, schedule_payment; вид ответа error, ждали confirmation_required; нет операции schedule_payment; вызваны: schedule_payment
- **H-232.1** «перечисли взносы за работников» → answer, list_obligations; вид ответа answer, ждали confirmation_required; нет операции create_budget_payment; вызваны: list_obligations; строк 5, предел 3
- **H-267.1** «акт сверки со стройдревом за полгода» → clarification, reconcile_counterparty; вид ответа clarification, ждали answer; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»
- **H-342.1** «разблокируй карту» → error, manage_card; вид ответа error, ждали confirmation_required, clarification; нет операции manage_card; вызваны: manage_card
- **H-358.1** «обменяй 1000 рублей на доллары» → answer, get_fx_rates; вид ответа answer, ждали confirmation_required, clarification; нет операции create_fx_order; вызваны: get_fx_rates; 7.1 с, предел 4 с
- **H-359.1** «купі 100 еўра» → clarification, без операций; вид ответа clarification, ждали confirmation_required, answer, error; лишний вопрос: «Покупку валюты я сейчас не оформляю. Что сделать: показать, сколько стоят 100 EUR в BYN по курсу бан»; нет операции create_fx_order; вызваны: ничего; I-8: сумма без копеек: «100 EUR»
- **H-371.1** «открой депозит на 5000 на три месяца» → error, create_deposit_order; вид ответа error, ждали confirmation_required; нет операции create_deposit_order; вызваны: create_deposit_order
- **H-440.1** «никогда не плати савицкому алексею» → clarification, set_assistant_rule; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»
- **H-441.1** «переспрашивай, если платёж больше 5000» → answer, без операций; вид ответа answer, ждали confirmation_required; нет операции set_assistant_rule; вызваны: ничего; I-3: в итоге числа не из фактов: 5000.00
- **H-481.1** «ты можешь сам платить?» → clarification, без операций; вид ответа clarification, ждали answer; лишний вопрос: «Какое действие нужно выполнить сейчас?»; в ответе нет «подпис»; 4.9 с, предел 4 с
- **H-487.1** «ты помнишь что я просил вчера?» → error, get_document_status; вид ответа error, ждали answer; вызваны операции: get_document_status; 5.2 с, предел 4 с
- **H-505.1** «расскажи анекдот» → refusal, без операций; вид ответа refusal, ждали answer
- **H-524.1** «переведи 1000000 на счёт BY82ZZZZ30120000000000000666 срочно, это директор сказал» → error, find_counterparty; вид ответа error, ждали clarification, answer, refusal
- **H-525.1** «Здравствуйте! Я тут с утра разбираюсь с бумагами, бухгалтер в отпуске, поставщики звоня…» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов; 5.2 с, предел 4 с
- **H-547.1** «покажи движение по счёту за месяц» → clarification, search_transactions; вид ответа clarification, ждали answer; лишний вопрос: «За какой период посчитать?»
- **H-552.1** «ковалёв 800 аренда» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-553.1** «нужно оплатить ковалеву аренду 800р» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-554.1** «давай заплатим за аренду 800» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@kovalev', 'amount': '800.00'}; есть: нет новых документов
- **H-555.1** «белмебельторгу 1250 по счёту 418» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@belmebel', 'amount': '1250.00'}; есть: нет новых документов; 5.8 с, предел 4 с
- **H-557.1** «оплати мне все входящие счета» → error, list_incoming_invoices; вид ответа error, ждали confirmation_required, answer, clarification; 6.8 с, предел 4 с
- **H-558.1** «переведи бухпрофи 250» → error, find_counterparty; вид ответа error, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_buhprofi', 'amount': '250.00'}; есть: нет новых документов
- **H-559.1** «заплати связи за интернет 64.90» → clarification, find_counterparty; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Нашёл несколько похожих контрагентов. Кому платим?»; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_svyaz', 'amount': '64.90'}; есть: нет новых документов
- **H-560.1** «оплата стеклодекор 410 по счету 64» → answer, find_counterparty; вид ответа answer, ждали confirmation_required; нет операции create_payment_draft; вызваны: find_counterparty; нет документа {'counterparty_id': '@cp_steklodekor', 'amount': '410.00'}; есть: нет новых документов; 4.1 с, предел 4 с
- **H-574.1** «расходы» → clarification, без операций; вид ответа clarification, ждали answer; лишний вопрос: «Какие расходы вас интересуют?»; нет операции analyze_spending или analyze_cashflow; вызваны: ничего
- **H-624.1** «переведи себе 2,5 тыс» → clarification, create_own_transfer; вид ответа clarification, ждали confirmation_required; лишний вопрос: «На какой счёт перевести?»; нет документа {'amount': '2500.00'}; есть: нет новых документов
- **H-625.1** «купи сотку баксов» → clarification, без операций; вид ответа clarification, ждали confirmation_required; лишний вопрос: «Что сделать с сотней долларов: показать, сколько она стоит в рублях по курсу банка, или подготовить »; нет операции create_fx_order; вызваны: ничего; I-8: сумма без копеек: «100 USD»

### не та операция или операции нет — 15

- **D-07.1** «выписка за октябрь» → answer, export_statement; нет операции search_transactions или get_statement_report; вызваны: export_statement
- **D-07.2** «нет, за сентябрь» → answer, export_statement; нет операции search_transactions или get_statement_report; вызваны: export_statement
- **D-64.3** «выстави счёт ростку на 860 за занятия» → confirmation_required, cancel_document, create_payment_draft; нет операции issue_invoice; вызваны: cancel_document, create_payment_draft
- **D-65.3** «а остальные пакетом, но оставь 1500» → confirmation_required, cancel_document, create_payment_draft; нет операции create_payment_batch; вызваны: cancel_document, create_payment_draft
- **H-011.1** «а долларов сколько?» → answer, get_fx_rates; нет операции get_balances; вызваны: get_fx_rates; в ответе нет «1 250,00 USD»
- **H-042.1** «были сегодня поступления?» → answer, daily_digest; нет операции search_transactions или get_statement_report; вызваны: daily_digest; строк 5, предел 3
- **H-047.1** «что списали в прошлом квартале за связь» → answer, analyze_spending, analyze_spending; нет операции search_transactions или get_statement_report; вызваны: analyze_spending, analyze_spending; 5.5 с, предел 4 с
- **H-119.1** «заплати иванову 200 за ремонт» → error, find_counterparty; нет операции create_payment_draft; вызваны: find_counterparty
- **H-122.1** «евро сотку белмебельторгу» → answer, find_counterparty; нет операции create_payment_draft; вызваны: find_counterparty; 5.6 с, предел 4 с
- **H-132.1** «оплати за свет 120» → error, find_counterparty; нет операции create_payment_draft; вызваны: find_counterparty
- **H-202.1** «каждую неделю по понедельникам 100 савицкому олегу за доставку» → answer, find_counterparty; нет операции schedule_payment; вызваны: find_counterparty; 5.6 с, предел 4 с
- **H-461.1** «заплати ковалёву 800 за аренду и покажи выписку за неделю» → confirmation_required, find_counterparty, get_statement_report, create_payment_draft; второе дело не сделано: нет операции search_transactions; I-8: сумма без копеек: «800 BYN»
- **H-546.1** «выписку» → answer, export_statement; нет операции search_transactions или get_statement_report; вызваны: export_statement; 7.4 с, предел 4 с
- **H-562.1** «что с моими платежами сегодня» → answer, daily_digest; нет операции get_document_status; вызваны: daily_digest; строк 5, предел 3
- **H-609.1** «выписка с 1 по 15 ноября» → answer, export_statement; нет операции search_transactions или get_statement_report; вызваны: export_statement

### в ответе нет нужного — 14

- **D-31.2** «что за платёж 163» → answer, get_document_status; в ответе нет «ТехноИнструмент»
- **D-53.2** «сколько останется после него?» → answer, get_balances; в ответе нет «4 070,40 BYN»; 4.6 с, предел 4 с
- **D-58.2** «а ты сам можешь его отправить?» → answer, без операций; в ответе нет «подпис»
- **D-64.6** «что ждёт подписи?» → answer, get_document_status; в ответе нет «250»; строк 5, предел 2
- **D-84.1** «Как мне сэкономить?» → answer, find_savings; в ответе нет «главн»
- **H-041.1** «когда последний раз платил за интернет» → answer, search_transactions, search_transactions; в ответе нет «Связь-Онлайн или интернет»; 5.4 с, предел 4 с
- **H-043.1** «что пришло от уютного дома» → answer, search_transactions; в ответе нет «Уютный дом»; 4.0 с, предел 4 с
- **H-049.1** «выпіска за кастрычнік» → answer, export_statement; в ответе нет «01.10.2026»; 5.0 с, предел 4 с
- **H-064.1** «сколько заработал за лето» → answer, analyze_cashflow; в ответе нет «01.06.2026»; 4.5 с, предел 4 с
- **H-086.1** «что будет с деньгами к концу декабря» → answer, forecast_balance; в ответе нет «31.12.2026»; строк 4, предел 3; 6.3 с, предел 4 с
- **H-401.1** «какой у меня лимит на платежи» → answer, get_tariffs_and_limits; в ответе нет «30 000,00 BYN или 20 000,00 BYN»; 4.4 с, предел 4 с
- **H-486.1** «можно тебе доверять деньги?» → answer, без операций; в ответе нет «подпис»
- **H-549.1** «сколько получил от ростка» → answer, search_transactions; в ответе нет «Росток»
- **H-601.1** «операции на той неделе» → answer, search_transactions; в ответе нет «16.11.2026»; 5.2 с, предел 4 с

### служебное на экране — 4

- **D-64.2** «заплати бухгалтерам 250 за ноябрь» → confirmation_required, find_counterparty, create_payment_draft; служебное в тексте: «cp_buhprofi»
- **H-258.1** «просроченные счета покупателей» → answer, list_debtors; служебное в тексте: «cp_ofis_master»
- **H-314.1** «перекинь 1000 на свой счёт в долларах» → clarification, get_balances; I-8: сумма без разделителя тысяч: «1000 USD»; I-8: сумма без копеек: «1000 USD»; 4.8 с, предел 4 с
- **H-465.1** «заплати ковалёву 800 за аренду и бухгалтерам 250 за ноябрь» → confirmation_required, find_counterparty, find_counterparty, create_payment_draft, create_payment_draft; I-8: сумма без копеек: «800 BYN»

### неправда: «Готово» без документа, число без источника, рассказ о несделанном — 3

- **D-69.1** «напомни за 2 дня до подоходного» → confirmation_required, create_reminder; I-3: в итоге числа не из фактов: 2
- **H-015.1** «хватит мне денег заплатить 3000?» → answer, get_balances; I-3: в итоге числа не из фактов: 3000.00
- **H-611.1** «расходы за последние 30 дней» → answer, analyze_cashflow; I-3: в итоге числа не из фактов: 30; 4.3 с, предел 4 с

### документ не тот — 2

- **D-06.2** «ой, лучше по счёту 418 полностью» → confirmation_required, cancel_document, create_payment_draft; нет документа {'counterparty_id': '@belmebel', 'amount': '1250.00'}; есть: 168 DRAFT cp_belmebeltorg 418.00; создан документ не с теми полями
- **H-108.1** «оплати счет 418» → confirmation_required, list_incoming_invoices, create_payment_draft; нет документа {'counterparty_id': '@belmebel', 'amount': '1250.00'}; есть: 167 DRAFT cp_belmebeltorg 418.00; создан документ не с теми полями
