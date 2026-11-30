// Отбор из ссылки ответа помощника («Выписка»): тот же период, слово, направление, сумма, получатель и счёт. Чужое и
// кривое в адресе не берётся; получатель и счёт — номера записей банка, имён в адресе нет (круг живых проверяющих, А6).

export interface Preset {
  from: string;
  to: string;
  word: string;
  direction: "all" | "credit" | "debit";
  amount: string;
  payee: string;
  account: string;
  /** Категория операций банка: «tax», «rent». */
  category: string;
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const AMOUNT = /^\d{1,12}(\.\d{1,2})?$/;
const ID = /^[A-Za-z0-9_-]{1,64}$/;
const CATEGORY = /^[a-z_]{2,32}$/;

export function readPreset(params: URLSearchParams): Preset | null {
  const [from, to] = [params.get("from") ?? "", params.get("to") ?? ""];
  if (!DATE.test(from) || !DATE.test(to) || from > to) return null;
  const dir = params.get("dir");
  const take = (name: string, rule: RegExp) => {
    const value = params.get(name) ?? "";
    return rule.test(value) ? value : "";
  };
  return {
    from,
    to,
    word: (params.get("q") ?? "").trim().slice(0, 80),
    direction: dir === "credit" || dir === "debit" ? dir : "all",
    amount: take("amount", AMOUNT),
    payee: take("payee", ID),
    account: take("account", ID),
    category: take("category", CATEGORY),
  };
}
