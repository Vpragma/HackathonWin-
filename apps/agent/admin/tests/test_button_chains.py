"""Каждая кнопка под любым ответом — по делу: гость и клиент, потоком и обычным запросом, словами вместо нажатия (А1, 30.11).

Живые проверяющие нажимали кнопки и получали «Сообщение пустое или слишком длинное». Здесь кнопки нажимаются на том же банке, что
и на сайте, цепочкой: просьба → кнопка → выбор или набранное → итог. Общее требование — `sense`: ответ не пустой и не BAD_REQUEST.
"""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

import json

import pytest

from apps.agent.tests.test_public_site import Site

EMPTY = "пустое или слишком длинное"


class Talk:
    """Разговор: реплика, нажатие по номеру (`press`) или по словам подписи, набранное после кнопки (`send` с номером)."""

    def __init__(self, site: Site, token: str, stream: bool = False, channel: str = "web", bank: str = "") -> None:
        self.site, self.token, self.stream, self.channel, self.bank = site, token, stream, channel, bank
        self.sid: str | None = None
        self.last: dict = {}

    def send(self, text: str, option_id: str | None = None) -> dict:
        body = {"message": text, "session_id": self.sid, "option_id": option_id, "channel": self.channel}
        head = {"Authorization": f"Bearer {self.token}", **({"X-Bank": self.bank} if self.bank else {})}
        path = "/v1/chat/stream" if self.stream else "/v1/chat"
        r = self.site.client.post(path, json={k: v for k, v in body.items() if v is not None}, headers=head)
        assert r.status_code == 200, r.text
        self.last = self.answer(r.text) if self.stream else r.json()
        self.sid = self.last["session_id"]
        return self.sense()

    @staticmethod
    def answer(text: str) -> dict:
        events = [block.splitlines() for block in text.replace("\r\n", "\n").split("\n\n") if block.strip()]
        data = [line[6:] for lines in events if "event: answer" in lines for line in lines if line.startswith("data: ")]
        assert len(data) == 1, text[-400:]
        return json.loads(data[0])

    def buttons(self) -> list[dict]:
        return self.last["options"] + ((self.last.get("error") or {}).get("next") or [])

    def press(self, what: str, like: str = "") -> dict:
        option = next(o for o in self.buttons() if (like in o["label"] if like else o["id"] == what))
        # экран шлёт подпись с обычными пробелами
        return self.send(option["label"].replace("\xa0", " "), option["id"])

    def sense(self) -> dict:
        a = self.last
        assert EMPTY not in json.dumps(a, ensure_ascii=False), a
        assert (a.get("error") or {}).get("code") != "BAD_REQUEST"
        assert a["summary"].strip() or a["error"] or a["refusal"], a
        return a


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Site(tmp_path_factory.mktemp("site"), HW_GUEST_MESSAGES=100000, HW_GUESTS_MAX=500, HW_PUBLIC_GUEST_LOGINS_PER_HOUR=100000)
    with s.client:
        yield s


@pytest.fixture
def talk(site):
    return Talk(site, site.guest()["access_token"])


def in_the_queue(talk: Talk, done: dict) -> None:
    """Сотрудника позвали на деле: разговор стоит в очереди пульта, документа не появилось (круг 2, п. 60)."""
    queue = [h for h in talk.site.client.app.state.admin.handoffs.items() if h.session_id == talk.sid]
    assert [h.status for h in queue] == ["waiting"] and "Позвал сотрудника" in done["summary"] and not done["pending_actions"], (queue, done["summary"])


def number(a: dict) -> str:
    (card,) = a["pending_actions"]
    return card["document_number"]


# --- каждый вид кнопки: просьба, которая её показывает, и что обязан сделать ответ -----------------------------------------
ERRORS = [
    ("заплати ковалёву 100000 за аренду", "reduce_amount", "confirmation_required"),
    ("заплати ковалёву 100000 за аренду", "other_account", "answer"),
    ("заплати ковалёву 100000 за аренду", "cancel", "answer"),
    ("оплати счёт техноинструмента", "reduce_amount", "confirmation_required"),
    ("открой депозит на 5000 на три месяца", "other_account", "answer"),
    ("заплати ковалеву 0 рублей", "edit_requisites", "answer"),
    ("заплати ковалеву 0 рублей", "cancel", "answer"),
    ("заплати иванову 200 за ремонт", "show_all", "clarification"),
    ("заплати иванову 200 за ремонт", "rephrase", "answer"),
    ("Покажи реквизиты Ромашки", "show_all", "clarification"),
    ("отмени документ № 999999", "show_all", "clarification"),
    ("статус платежа 156", "show_all", "clarification"),
    ("статус платежа 156", "rephrase", "answer"),
]
QUESTIONS = [
    ("заплати 300 за ремонт", "o1", "confirmation_required"), ("заплати 300", "o1", "clarification"), ("заплати 300", "o2", "clarification"), ("заплати 300", "other", "clarification"),
    ("скинь кавалеву пятихатку за аренду", "o1", "confirmation_required"),
    ("заплати ковалеву", "o1", "confirmation_required"), ("заплати ковалеву", "other", "clarification"),
    ("кинь 50 баксов ковалёву", "o1", "confirmation_required"), ("кинь 50 баксов ковалёву", "other", "clarification"),
    ("отправь 100 руб в фсзн", "o1", "confirmation_required"), ("отправь 100 руб в фсзн", "other", "clarification"),
    ("закинь налог в имнс", "o1", "confirmation_required"), ("Сколько я потратил в последнем месяце?", "o2", "answer"),
    ("закинь 2 тыщи на вклад", "o1", "confirmation_required"), ("внеси досрочно 2000 по кредиту", "o2", "confirmation_required"),
    ("перейди на пакет подешевле", "o1", "confirmation_required"), ("повтори платёж", "o1", "confirmation_required"),
    ("внеси досрочно", "other", "clarification"), ("внеси досрочно", "o1", "clarification"),
    # денег на всё не хватает — вариант «на сколько хватает», а не тупик (круг живых проверяющих, Б10)
    ("Погаси кредит полностью", "o1", "confirmation_required"), ("Погаси кредит полностью", "o2", "answer"),
]  # fmt: skip
# потоком идёт тот же ход ядра, что и обычным запросом: каждый четвёртый вид — чтобы не гонять всё дважды
BOTH = [(x, False) for x in ERRORS + QUESTIONS] + [(x, True) for x in (ERRORS + QUESTIONS)[::4]]


@pytest.mark.parametrize(("case", "stream"), BOTH, ids=lambda x: str(x))
def test_every_kind_of_button_answers_to_the_point(site, case, stream):
    said, what, kind = case
    talk = Talk(site, site.guest()["access_token"], stream=stream)
    talk.send(said)
    assert any(o["id"] == what for o in talk.buttons()), (said, talk.last["kind"], [o["id"] for o in talk.buttons()])
    done = talk.press(what)
    assert done["kind"] == kind, (done["summary"], done["error"])
    assert bool(done["pending_actions"]) is (kind == "confirmation_required")


@pytest.mark.parametrize(
    ("said", "what", "kind"), [x for x in ERRORS if x[1] in ("show_all", "reduce_amount", "cancel")] + QUESTIONS[:3], ids=lambda x: str(x)
)
def test_client_by_password_presses_the_same_buttons(site, said, what, kind):
    talk = Talk(site, site.ready()["access_token"])
    talk.send(said)
    assert talk.press(what)["kind"] == kind


# --- цепочки ----------------------------------------------------------------------------------------------------------
def test_list_of_payees_continues_the_payment(talk):
    talk.send("заплати иванову 200 за ремонт")
    asked = talk.press("show_all")
    assert len(asked["options"]) >= 4 and asked["options"][-1]["label"] == "Напишу сам"
    done = talk.press("", like="Ковалёв")
    assert done["kind"] == "confirmation_required" and "Ковалёв" in done["summary"] and "200,00" in done["summary"]


def test_list_then_own_words(talk):
    talk.send("заплати иванову 200 за ремонт")
    talk.press("show_all")
    done = talk.send("ковалёву")  # «Напишу сам» на экране ничего не шлёт: ответ приходит словами
    assert done["kind"] == "confirmation_required" and "Ковалёв" in done["summary"]


def test_list_continues_a_question_and_an_invoice(site):
    talk = Talk(site, site.guest()["access_token"])
    talk.send("Покажи реквизиты Ромашки")
    talk.press("show_all")
    assert "УНП 993000010" in talk.press("", like="Белмебельторг")["summary"]
    talk = Talk(site, site.guest()["access_token"])
    talk.send("выставь счёт Пупкинзону 300 за доски")
    asked = talk.press("show_all")
    assert not any("ФСЗН" in o["label"] or "Инспекция" in o["label"] for o in asked["options"])  # им счёт не выставляют
    done = talk.press("", like="Уютный дом")
    assert done["kind"] == "confirmation_required" and "300,00" in done["summary"]


def test_whole_list_is_reachable_page_by_page(site):
    """«Могу показать весь список»: каждый получатель справочника достижим кнопкой «Показать ещё», ни один не показан дважды."""
    talk = Talk(site, site.guest()["access_token"])
    talk.send("заплати иванову 200 за ремонт")
    talk.press("show_all")
    seen: list[str] = []
    while True:
        seen += [o["label"] for o in talk.last["options"] if o["id"].startswith("o") and o["id"] != "other"]
        if not any(o["id"] == "more" for o in talk.last["options"]):
            break
        talk.press("more") if len(seen) % 2 else talk.send("покажи ещё")
    core = site.bank.state.core
    mine = core.client_by_profile("guest1").id if any(c.profile == "guest1" for c in core.data.clients) else ""
    assert len(seen) == len(set(seen)) == sum(1 for c in core.data.counterparties if c.client_id == (mine or "cl_main"))
    done = talk.press("", like=seen[-1][:12])  # и с последней страницы выбор продолжает ту же просьбу
    assert done["kind"] in ("confirmation_required", "clarification") and "Спросил" not in done["summary"]


@pytest.mark.parametrize("words", ["2", "2.", "2)", "№ 2", "номер 2", "вариант 2", "под номером два", "второй", "давай второй вариант", "второе"])
def test_number_of_the_option_is_the_option(site, words):
    talk = Talk(site, site.guest()["access_token"])
    asked = talk.send("закинь налог в имнс")
    assert asked["kind"] == "clarification" and len(asked["options"]) == 2
    done = talk.send(words)
    assert done["kind"] == "confirmation_required" and "IV квартал" in done["summary"], done["summary"]


def test_number_is_the_sum_when_the_sum_is_asked(site):
    """На вопрос «сколько?» число — сумма, а не номер варианта; «вариант 1» — вариант."""
    talk = Talk(site, site.guest()["access_token"])
    talk.send("заплати ковалеву за аренду")
    assert "2,00" in talk.send("2")["summary"].replace("\xa0", " ")
    talk = Talk(site, site.guest()["access_token"])
    talk.send("заплати ковалеву за аренду")
    assert "800,00" in talk.send("вариант 1")["summary"].replace("\xa0", " ")


def test_number_of_the_document_is_the_document(site):
    talk = Talk(site, site.guest()["access_token"])
    talk.send("отмени документ № 999999")
    talk.press("show_all")
    assert "№ 157 отмен" in talk.send("157")["summary"]


def test_list_of_documents(site):
    talk = Talk(site, site.guest()["access_token"])
    talk.send("статус платежа 156")
    talk.press("show_all")
    shown = talk.press("", like="№ 158")
    assert shown["kind"] == "answer" and "№ 158" in shown["summary"]
    talk = Talk(site, site.guest()["access_token"])
    talk.send("отмени документ № 999999")
    asked = talk.press("show_all")
    assert "отменить" in asked["summary"].lower()
    assert "отменён" in talk.press("o1")["summary"]


TYPED = [
    ("заплати иванову 200 за ремонт", "rephrase", "ковалёву", "confirmation_required", "Ковалёв"),
    ("Покажи реквизиты Ромашки", "rephrase", "Белмебельторг", "answer", "УНП 993000010"),
    ("найди контрагента Пупкинзон", "rephrase", "ковалёв", "answer", "Ковалёв"),
    ("статус платежа 156", "rephrase", "158", "answer", "№ 158"),
    ("переведи 100", "rephrase", "ковалёву", "confirmation_required", "100,00"),
    ("заплати ковалеву 0 рублей за ремонт", "edit_requisites", "150", "confirmation_required", "150,00"),
    ("найди контрагента Пупкинзон", "rephrase", "сколько денег на счёте?", "answer", "4 870,40"),
]


@pytest.mark.parametrize("stream", [False, True], ids=["plain", "stream"])
@pytest.mark.parametrize(("said", "what", "typed", "kind", "has"), TYPED, ids=lambda x: str(x))
def test_typed_after_a_cursor_button_answers_the_same_question(site, said, what, typed, kind, has, stream):
    """На экране кнопка только ставит курсор; набранное приходит с её номером и продолжает ту же просьбу."""
    talk = Talk(site, site.guest()["access_token"], stream=stream)
    talk.send(said)
    if not any(o["id"] == what for o in talk.buttons()):
        pytest.skip("помощник понял эту просьбу — кнопки нет")
    done = talk.send(typed, what)
    assert done["kind"] == kind and has in done["summary"].replace("\xa0", " "), done["summary"]


def test_new_payment_after_a_finished_document(site):
    talk = Talk(site, site.guest()["access_token"])
    talk.send("отмени платёж № 156")
    assert "new_payment" in [o["id"] for o in talk.buttons()]
    done = talk.send("ковалёву 150 за аренду", "new_payment")
    assert done["kind"] == "confirmation_required" and "150,00" in done["summary"]


# --- повторное нажатие и кнопки, которых уже нет ---------------------------------------------------------------------------
def test_second_press_makes_no_second_document(talk):
    talk.send("заплати ковалёву 100000 за аренду")
    old = talk.buttons()
    first = number(talk.press("reduce_amount"))
    again = talk.send(next(o["label"] for o in old if o["id"] == "reduce_amount"), "reduce_amount")
    assert again["pending_actions"] == [] and first in again["summary"]


def test_second_press_of_an_answered_question(talk):
    talk.send("заплати 300 за ремонт")
    old = talk.buttons()
    first = number(talk.press("o1"))
    again = talk.send(old[0]["label"], "o1")
    assert again["pending_actions"] == [] and first in again["summary"]


def test_old_question_is_answered_later(talk):
    """Между вопросом и ответом человек спросил другое: вариант прежнего вопроса продолжает прежнее дело."""
    talk.send("заплати 300 за ремонт")
    old = talk.buttons()
    talk.send("сколько денег на счёте")
    done = talk.send(old[0]["label"], "o1")
    assert done["kind"] == "confirmation_required" and "300,00" in done["summary"]


GONE = [
    ("show_all", "Показать список"), ("rephrase", "Уточню запрос"), ("other_account", "Выбрать другой счёт"), ("cancel", "Отменить"),
    ("reduce_amount", "Заплатить 100,00 BYN"), ("new_payment", "Новый платёж"), ("check_status", "Проверить статус"), ("o1", "ИП Ковалёв"),
    ("restart", "Начать заново"), ("operator", "Позвать сотрудника"), ("retry", "Повторить"),
]  # fmt: skip


@pytest.mark.parametrize(("what", "label"), GONE, ids=lambda x: str(x))
def test_button_of_a_talk_that_is_gone(talk, what, label):
    """Сервис перезапустили, разговор на экране остался: кнопка отвечает по-человечески и ничего не делает с деньгами."""
    done = talk.send(label, what)
    if what != "operator":
        assert done["pending_actions"] == [] and done["kind"] in ("answer", "clarification"), done["kind"]


def test_give_up_and_start_again(site):
    for words in ("Начать заново", None):
        talk = Talk(site, site.guest()["access_token"])
        for said in ("заплати ковалеву", "не знаю", "ну не знаю я"):
            talk.send(said)
        assert [o["id"] for o in talk.last["options"]] == ["restart", "operator"]
        assert "Начнём заново" in (talk.send(words) if words else talk.press("restart"))["summary"]
        assert "4 870,40" in talk.send("сколько денег на счёте")["summary"].replace("\xa0", " ")


# --- слова вместо нажатия: Telegram и голос -------------------------------------------------------------------------------
WORDS = [
    ("заплати ковалёву 100000 за аренду", "отменить", "answer", "ничего не делаю"),
    ("заплати ковалёву 100000 за аренду", "Подготовить платёж на 4 870,40 BYN", "confirmation_required", "4 870,40"),
    ("заплати ковалёву 100000 за аренду", "выбрать другой счёт", "answer", "Другого счёта"),
    ("заплати ковалёву 100000 за аренду", "позвать оператора", "answer", "Позвал сотрудника"),
    ("заплати иванову 200 за ремонт", "показать список", "clarification", "Кого выбрать"),
    ("заплати иванову 200 за ремонт", "покажи весь список", "clarification", "Кого выбрать"),
    ("заплати ковалёву 100000 за аренду", "не надо", "answer", "ничего не делаю"),
    ("заплати ковалёву 100000 за аренду", "другой счёт", "answer", "Другого счёта"),
    ("заплати 300", "второй", "clarification", "назначении"),
    ("заплати 300", "напишу сам", "clarification", "своими словами"),
]


@pytest.mark.parametrize(("said", "words", "kind", "has"), WORDS, ids=lambda x: str(x))
def test_words_of_a_button_work_without_buttons(site, said, words, kind, has):
    talk = Talk(site, site.guest()["access_token"], channel="telegram")
    talk.send(said)
    done = talk.send(words)
    assert done["kind"] == kind and has in done["summary"].replace("\xa0", " "), done["summary"]
    if has == "Позвал сотрудника":
        in_the_queue(talk, done)


def test_words_of_a_button_mean_the_button_only_right_under_it(site):
    """«Не надо» и «покажи список» — кнопка, только пока ошибка на экране последняя: дальше это обычные слова."""
    talk = Talk(site, site.guest()["access_token"])
    talk.send("заплати иванову 200 за ремонт")
    talk.send("сколько денег на счёте")
    assert "Кого выбрать" not in talk.send("показать список")["summary"]


def test_guest_presses_at_once_but_not_twice(tmp_path):
    """Гость пишет не чаще раза в две секунды, а кнопку под ответом нажимает сразу; двойное нажатие вторым сообщением не станет."""
    s = Site(tmp_path, HW_GUEST_GAP_S=2)
    mono = [100.0]
    s.app.state.agent.guests._mono = lambda: mono[0]
    with s.client:
        talk = Talk(s, s.guest()["access_token"])
        talk.send("заплати иванову 200 за ремонт")
        mono[0] += 0.5
        assert s.say(talk.token, "сколько денег", session_id=talk.sid).status_code == 429
        assert talk.press("show_all")["kind"] == "clarification"
        mono[0] += 0.1
        label = talk.last["options"][0]["label"]
        assert s.say(talk.token, label, session_id=talk.sid, option_id="o1").status_code == 429
        mono[0] += 0.4
        assert talk.press("", like="Ковалёв")["kind"] == "confirmation_required"


def test_telegram_names_what_can_be_done(site):
    """В чате Telegram кнопок нет: что можно сделать, написано строками, и слова строки работают."""
    from apps.telegram.bot import Handler
    from apps.telegram.links import LinkStore

    talk = Talk(site, site.guest()["access_token"], channel="telegram")
    body = talk.send("заплати иванову 200 за ремонт")
    handler = Handler.__new__(Handler)
    handler.links = LinkStore()
    text = Handler.format(handler, None, body)
    assert "— Показать список" in text and "— Уточню запрос" in text


def test_words_of_a_cursor_button_then_the_answer(site):
    talk = Talk(site, site.guest()["access_token"], channel="telegram")
    talk.send("заплати иванову 200 за ремонт")
    assert "Напишите" in talk.send("уточню запрос")["summary"]
    done = talk.send("ковалёву")
    assert done["kind"] == "confirmation_required" and "Ковалёв" in done["summary"] and "200,00" in done["summary"]


@pytest.mark.parametrize("stream", [False, True], ids=["plain", "stream"])
def test_guest_moves_money_to_own_card_in_three_turns(site, stream):
    """Снимок 7 проверяющих: «скинь мне денег» → «100». У копии клиента личная карта осталась с чужим УНП — банк её «не находил»."""
    talk = Talk(site, site.guest()["access_token"], stream=stream)
    talk.send("скинь мне денег")
    assert talk.last["kind"] == "clarification", talk.last["summary"]
    done = talk.send("100")
    assert done["kind"] == "confirmation_required" and "100,00" in done["summary"], (done["summary"], done["error"])
    assert "личную карту" in done["summary"]


@pytest.mark.parametrize("said", ["нет, 150", "лучше 150", "не 300, а 150"])
def test_own_transfer_amount_is_corrected_without_a_crash(site, said):
    """Круг проверяющих 2: «кинь мне на карту 300» → «нет, 150» — сбой помощника (у документа без назначения искали его)."""
    talk = Talk(site, site.guest()["access_token"])
    first = talk.send("кинь мне на карту 300")
    assert first["kind"] == "confirmation_required" and "300,00" in first["summary"], first["summary"]
    second = talk.send(said)
    assert second["kind"] == "confirmation_required" and "150,00" in second["summary"], (second["summary"], second["error"])


@pytest.mark.parametrize(
    "said", ["переведи 100 себе и 50 ковалёву за аренду", "заплати ковалёву 50 за аренду и себе на карту 100"]
)
def test_two_payments_in_one_phrase_are_both_prepared(site, said):
    """Круг проверяющих 2, п. 11: из двух дел сделал одно и промолчал."""
    talk = Talk(site, site.guest()["access_token"])
    a = talk.send(said)
    assert a["kind"] == "confirmation_required" and len(a["pending_actions"]) == 2, (a["summary"], a["pending_actions"])
    assert "100,00" in a["summary"] and "50,00" in a["summary"], a["summary"]
