"""Во что обойдётся платёж. Комиссию называет банк: заранее, предпроверкой, или только в созданном документе. Чего
банк не назвал, того помощник не придумывает: «комиссию назовёт банк», а не «комиссия 0,00»."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from apps.agent import texts
from apps.common.bank import Document, Precheck
from apps.common.money import Currency, format_money, q

Z = Decimal("0.00")


def fee_of(doc: Document | None, amount: Decimal | None = None) -> tuple[Decimal | None, Decimal | None]:
    """Комиссия и «всего спишется» из документа банка. Банк их не прислал — (None, None): ноль не придумываем."""
    if doc is None:
        return None, None
    amount = amount if amount is not None else doc.amount
    if doc.total_debit is not None and amount is not None and doc.total_debit >= amount:
        return q(doc.total_debit - amount), q(doc.total_debit)
    if "fee" in doc.model_fields_set and amount is not None:
        return q(doc.fee), q(amount + doc.fee)
    return None, None


@dataclass(frozen=True)
class Cost:
    fee: Decimal | None  # None — банк комиссию ещё не назвал
    total: Decimal | None
    after: Decimal  # останется на счёте: с комиссией, а пока её нет — без неё
    late: bool  # комиссию назвал только документ: до его создания её не знал никто

    @property
    def known(self) -> bool:
        return self.fee is not None and self.total is not None

    @property
    def shortfall(self) -> Decimal:
        return q(-self.after) if self.after < 0 else Z

    def line(self, amount: Decimal, currency: Currency | str = Currency.BYN, *, overdraft: Decimal = Z) -> str:
        """Строка ответа: «Сумма 228,50 + комиссия банка 1,20 = спишется 229,70 BYN. На счёте останется …», а с
        овердрафтом — сколько своих денег. Комиссии банк ещё не назвал — остаток без неё, и об этом сказано."""
        from apps.agent.tools.wave2.common import balance_text, rest_text  # общий модуль второй волны зовёт нас самих

        if not self.known:
            return f"{rest_text(self.after, currency, overdraft)} {texts.t('after_payment.fee_unknown')}"
        if self.shortfall:
            short = format_money(self.shortfall, currency)
            return texts.t("after_payment.fee_short", fee=format_money(self.fee, currency),
                           total=format_money(self.total, currency), shortfall=short)  # fmt: skip
        return balance_text(self.after, currency, amount=amount, fee=self.fee, total=self.total, overdraft=overdraft)


def cost_of(pre: Precheck, doc: Document | None, amount: Decimal) -> Cost:
    if pre.fee_known:
        return Cost(pre.fee, pre.total_debit, q(pre.available - pre.total_debit), late=False)
    fee, total = fee_of(doc, amount)
    return Cost(fee, total, q(pre.available - (total if total is not None else amount)), late=True)
