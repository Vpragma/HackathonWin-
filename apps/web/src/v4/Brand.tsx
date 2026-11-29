import { useEffect, useId, useRef, useState } from "react";
import { bankName, chooseBank, currentBank, type BankId } from "../bankChoice";
import { BankMark, Icon } from "../components/Icon";
import { config } from "../config";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

/**
 * Знак помощника (docs/17-design-v4.md, «Продукт — ИИ-помощник»): свой предмет, не знак банка. Круг с мягким
 * переливом акцента и четырёхлучевая искра — то, по чему продукт узнают как ИИ-помощника. Градиент разрешён
 * (запреты штаба на украшения сняты, docs/17, п. 2); цвета — токены акцента.
 */
export function AssistantMark({ size = 32, glow = false }: { size?: number; glow?: boolean }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg className="assistant-mark" data-glow={glow ? "true" : undefined} width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id={`am-${id}`} cx="30%" cy="25%" r="85%">
          <stop offset="0" className="assistant-mark__hi" />
          <stop offset="1" className="assistant-mark__lo" />
        </radialGradient>
      </defs>
      <circle cx="20" cy="20" r="20" fill={`url(#am-${id})`} />
      <path className="assistant-mark__spark" d="M20 8.5c.9 5.9 4.6 9.6 10.5 10.5v2c-5.9.9-9.6 4.6-10.5 10.5h-2c-.9-5.9-4.6-9.6-10.5-10.5v-2C13.4 18.1 17.1 14.4 18 8.5z" transform="translate(1 0)" />
    </svg>
  );
}

/** Имя помощника рядом со знаком. */
export function AssistantName({ size = 32 }: { size?: number }) {
  return (
    <span className="assistant-name">
      <AssistantMark size={size} />
      <span className="assistant-name__text">{config.productName}</span>
    </span>
  );
}

/**
 * «Подключён к: Банк Вежа ▾» — помощник подключается к банку, а не живёт в нём (docs/17, «Продукт», п. 2). В списке —
 * второй банк: переход в него — новый вход (пропуск выдаёт сам банк), разговор и данные не смешиваются.
 */
export function BankSwitch({ compact = false }: { compact?: boolean }) {
  const { logout } = useSession();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const bank = currentBank();
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  async function switchTo(id: BankId) {
    setOpen(false);
    if (id === bank) return;
    await logout();
    chooseBank(id);
    window.location.assign(`/login?bank=${id}`);
  }

  return (
    <div className="bank-switch" ref={box} data-compact={compact ? "true" : undefined}>
      <button type="button" className="bank-switch__button" aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen((v) => !v)}>
        <BankMark bank={bank} size={compact ? 18 : 20} />
        <span className="bank-switch__text">
          {compact ? null : <span className="bank-switch__label">{t("v4.connected_to")}</span>}
          <span className="bank-switch__name">{bankName(bank)}</span>
        </span>
        <Icon name="chevron-down" size={16} />
      </button>
      {open ? (
        <div className="bank-switch__menu" role="menu">
          <p className="bank-switch__hint">{t("v4.connected_hint")}</p>
          {(["a", "b"] as BankId[]).map((id) => (
            <button key={id} type="button" role="menuitemradio" aria-checked={id === bank} className="bank-switch__item" onClick={() => void switchTo(id)}>
              <BankMark bank={id} size={24} />
              <span>{bankName(id)}</span>
              {id === bank ? <Icon name="check" size={18} /> : <span className="bank-switch__go">{t("v4.connect")}</span>}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
