"""Исходные данные банка в памяти. Все люди, компании, УНП и счета вымышлены; код банка несуществующий.

Даты строятся от «сегодня» часов банка: «вчера» и «на этой неделе» работают в любой день.
Метки сценариев из `evals/PLAN.md` (@kovalev, @belmebel, @acc_byn, @tx_45, @doc_draft1…) — в `LABELS`.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

from apps.agent.gateway.memory import BANK_BIC, OTHER_BIC, MemoryBank, make_iban
from apps.common.bank import (
    Account,
    Balance,
    BankErrorCode,
    ClientProfile,
    Counterparty,
    DocStatus,
    Document,
    FxRate,
    Invoice,
    Limits,
    Obligation,
    PaymentDraftInput,
    RejectReason,
    StatusChange,
    Tariff,
    Transaction,
)
from apps.common.clock import MINSK, Clock, FixedClock
from apps.common.money import Currency

MAIN = "cl_main"
SECOND = "cl_second"

LABELS: dict[str, str] = {
    "@ip1": MAIN,
    "@ip2": SECOND,
    "@acc_byn": "acc_byn",
    "@acc_usd": "acc_usd",
    "@acc2_byn": "acc2_byn",
    "@kovalev": "cp_kovalev",
    "@belmebel": "cp_belmebel",
    "@belmebel_twin": "cp_belmebelservis",
    "@new_cp": "cp_new",
    "@imns": "cp_imns",
    "@fszn": "cp_fszn",
    "@inv_418": "inv_418",
    "@tx_45": "tx_45",
    "@doc_draft1": "doc_draft1",
    "@doc_draft2": "doc_draft2",
    "@doc_rejected": "doc_rejected",
    "@doc_executed": "doc_executed",
}


def _at(day, hour: int = 10, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=MINSK)


def build_demo_bank(clock: Clock | None = None) -> MemoryBank:
    clock = clock or FixedClock()
    bank = MemoryBank(clock=clock)
    today = clock.today()
    now = clock.now()

    bank.tariffs = [
        Tariff(code="PAY_SAME_BANK", title="Платёж внутри банка", fixed=Decimal("0.00")),
        Tariff(
            code="PAY_OTHER_BANK",
            title="Платёж в другой банк",
            fixed=Decimal("0.00"),
            percent=Decimal("0.10"),
            min_fee=Decimal("1.20"),
            max_fee=Decimal("25.00"),
        ),
        Tariff(code="PAY_BUDGET", title="Платёж в бюджет", fixed=Decimal("0.00")),
        Tariff(code="PAY_URGENT", title="Срочный платёж", fixed=Decimal("5.00")),
    ]
    bank.fx = [
        FxRate(currency=Currency.USD, buy=Decimal("3.2100"), sell=Decimal("3.2650"), as_of=now),
        FxRate(currency=Currency.EUR, buy=Decimal("3.4800"), sell=Decimal("3.5450"), as_of=now),
    ]

    # --- основной ИП -------------------------------------------------------------------------------
    main = bank.add_client(
        ClientProfile(id=MAIN, name="ИП Савицкая Алина Викторовна", short_name="Алина Савицкая", unp="990100017")
    )
    acc_byn = Account(
        id="acc_byn",
        kind="current",
        title="Расчётный счёт BYN",
        iban=make_iban("XUCB", "3013", "0000000100010001"),
        currency=Currency.BYN,
        is_default=True,
    )
    acc_usd = Account(
        id="acc_usd",
        kind="currency",
        title="Валютный счёт USD",
        iban=make_iban("XUCB", "3013", "0000000100020001"),
        currency=Currency.USD,
    )
    for acc, amount in ((acc_byn, Decimal("4870.40")), (acc_usd, Decimal("1200.00"))):
        main.accounts[acc.id] = acc
        main.balances[acc.id] = Balance(
            account_id=acc.id, currency=acc.currency, balance=amount, available=amount, as_of=now
        )
    main.limits["acc_byn"] = Limits(
        account_id="acc_byn",
        single_payment_max=Decimal("20000.00"),
        daily_max=Decimal("30000.00"),
        monthly_max=Decimal("150000.00"),
    )

    def cp(
        id_: str,
        name: str,
        unp: str | None,
        acc_tail: str,
        bic: str = OTHER_BIC,
        kind: str = "legal",
        count: int = 0,
        usual: str | None = None,
        last_days_ago: int | None = None,
        bank_name: str = "Другой учебный банк",
    ) -> Counterparty:
        code = "XUCB" if bic == BANK_BIC else "XOTH"
        c = Counterparty(
            id=id_,
            name=name,
            unp=unp,
            iban=make_iban(code, "3012", acc_tail),
            bic=bic,
            bank_name="Учебный банк" if bic == BANK_BIC else bank_name,
            kind=kind,  # type: ignore[arg-type]
            is_new=count == 0,
            payments_count=count,
            last_payment_at=today - timedelta(days=last_days_ago) if last_days_ago is not None else None,
            usual_amount=Decimal(usual) if usual else None,
        )
        main.counterparties[c.id] = c
        return c

    kovalev = cp(
        "cp_kovalev",
        "ИП Ковалёв Сергей Михайлович",
        "991000029",
        "0000000200010001",
        bic=BANK_BIC,
        kind="individual_entrepreneur",
        count=6,
        usual="800.00",
        last_days_ago=28,
    )
    belmebel = cp(
        "cp_belmebel",
        "ООО «Белмебельторг»",
        "991000045",
        "0000000300010001",
        count=6,
        usual="1250.00",
        last_days_ago=31,
    )
    cp(
        "cp_belmebelservis",
        "ООО «Белмебельсервис»",
        "991000061",
        "0000000300020001",
        count=2,
        usual="300.00",
        last_days_ago=60,
    )
    cp("cp_new", "ООО «Новый поставщик»", "991000087", "0000000400010001", count=0)
    cp(
        "cp_imns",
        "Инспекция МНС по Ленинскому району г. Минска",
        "991000103",
        "0000000500010001",
        kind="budget",
        count=4,
        usual="1480.00",
        last_days_ago=60,
        bank_name="Учебное казначейство",
    )
    cp(
        "cp_fszn",
        "Фонд социальной защиты населения",
        "991000129",
        "0000000600010001",
        kind="budget",
        count=4,
        usual="290.00",
        last_days_ago=40,
    )

    def tx(
        id_: str,
        days_ago: int,
        direction: str,
        amount: str,
        cp_obj: Counterparty | None,
        purpose: str,
        cat: str | None = None,
        name: str = "",
    ) -> None:
        main.transactions.append(
            Transaction(
                id=id_,
                account_id="acc_byn",
                booked_at=_at(today - timedelta(days=days_ago), 11),
                direction=direction,  # type: ignore[arg-type]
                amount=Decimal(amount),
                currency=Currency.BYN,
                counterparty_id=cp_obj.id if cp_obj else None,
                counterparty_name=cp_obj.name if cp_obj else name,
                purpose=purpose,
                category=cat,
            )
        )

    for i, days in enumerate((88, 58, 28)):
        tx(f"tx_rent_{i}", days, "debit", "800.00", kovalev, "Аренда помещения по договору № 12-А", "rent")
    tx("tx_belmebel_1", 31, "debit", "1250.00", belmebel, "Оплата по счёту № 377 за фурнитуру", "goods")
    tx("tx_45", 1, "debit", "45.00", None, "Плата за обслуживание счёта за месяц", "fee", name="Учебный банк")
    tx("tx_in_1", 3, "credit", "2300.00", None, "Оплата по договору № 5 за услуги", "income", name="ООО «Тихий двор»")
    tx("tx_in_2", 10, "credit", "1700.00", None, "Поступления по терминалу", "acquiring", name="Учебный банк")

    main.invoices["inv_418"] = Invoice(
        id="inv_418",
        direction="incoming",
        number="418",
        issued_at=today - timedelta(days=8),
        due_date=today + timedelta(days=7),
        counterparty_id="cp_belmebel",
        amount=Decimal("1250.00"),
        description="Фурнитура мебельная, 50 комплектов",
    )
    main.obligations["obl_income_tax"] = Obligation(
        id="obl_income_tax",
        kind="tax",
        title="Подоходный налог за IV квартал 2026",
        amount=Decimal("1480.00"),
        due_date=today + timedelta(days=55),
        recipient_id="cp_imns",
    )
    main.obligations["obl_fszn"] = Obligation(
        id="obl_fszn",
        kind="fszn",
        title="Взносы в ФСЗН за ноябрь",
        amount=Decimal("290.00"),
        due_date=today + timedelta(days=20),
        recipient_id="cp_fszn",
    )

    def doc(
        id_: str, number: str, status: DocStatus, payee: Counterparty, amount: str, purpose: str, days_ago: int
    ) -> Document:
        created = _at(today - timedelta(days=days_ago), 9)
        fields = PaymentDraftInput(
            from_account_id="acc_byn", counterparty_id=payee.id, amount=Decimal(amount), purpose=purpose
        )
        d = Document(
            id=id_,
            number=number,
            status=status,
            title="Платёжное поручение",
            fields=fields,
            payee=payee.model_copy(deep=True),
            amount=Decimal(amount),
            fee=bank.fee_by(bank.tariff_for(payee, fields), Decimal(amount)),
            fingerprint="",
            created_at=created,
            updated_at=created,
            idempotency_key=f"seed_{id_}",
            status_history=[StatusChange(status=DocStatus.DRAFT, at=created)],
            expires_at=now + timedelta(days=3) if status is DocStatus.DRAFT else None,
        )
        if status is not DocStatus.DRAFT:
            d.status_history.append(StatusChange(status=status, at=created + timedelta(minutes=5)))
        d.fingerprint = bank._fingerprint(main, d)
        main.documents[d.id] = d
        return d

    belmebelservis = main.counterparties["cp_belmebelservis"]
    doc("doc_draft1", "51", DocStatus.DRAFT, belmebelservis, "300.00", "Оплата за сервисное обслуживание", 0)
    doc("doc_draft2", "52", DocStatus.DRAFT, belmebel, "150.00", "Предоплата за образцы фурнитуры", 0)
    rejected = doc("doc_rejected", "49", DocStatus.REJECTED, belmebelservis, "300.00", "Оплата за ремонт", 4)
    rejected.reject_reason = RejectReason(
        code=BankErrorCode.INVALID_REQUISITES,
        field="payee.iban",
        bank_message="Счёт получателя закрыт",
        details={"reason": "closed_account"},
    )
    doc("doc_executed", "48", DocStatus.EXECUTED, kovalev, "800.00", "Аренда помещения по договору № 12-А", 28)

    # --- второй ИП: немного данных, чтобы показать разграничение доступа -----------------------------
    second = bank.add_client(
        ClientProfile(id=SECOND, name="ИП Жук Павел Андреевич", short_name="Павел Жук", unp="990200014")
    )
    acc2 = Account(
        id="acc2_byn",
        kind="current",
        title="Расчётный счёт BYN",
        iban=make_iban("XUCB", "3013", "0000000900010001"),
        currency=Currency.BYN,
        is_default=True,
    )
    second.accounts[acc2.id] = acc2
    second.balances[acc2.id] = Balance(
        account_id=acc2.id, currency=Currency.BYN, balance=Decimal("610.00"), available=Decimal("610.00"), as_of=now
    )
    second.counterparties["cp2_supplier"] = Counterparty(
        id="cp2_supplier",
        name="ООО «Зерновой двор»",
        unp="991000145",
        iban=make_iban("XOTH", "3012", "0000000700010001"),
        bic=OTHER_BIC,
        bank_name="Другой учебный банк",
        payments_count=1,
    )
    return bank
