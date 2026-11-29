import { useEffect, useId, useRef, useState } from "react";
import { bankDative, bankName, chooseBank, currentBank, type BankId } from "../bankChoice";
import { BankMark, Icon } from "../components/Icon";
import { config } from "../config";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

/**
 * Знак помощника (docs/17, «Продукт — ИИ-помощник»): светящаяся сфера — свет, а не талисман. Круг 3: пузырь с
 * «глазами» проверяющий назвал самой «нейросетевой» деталью (предмет, названный дешёвым, убирается); круг 2: искра —
 * знак Gemini. Перелив цвета акцента и блик — токенами; свечение — только у крупной сферы на главной.
 */
export function AssistantMark({ size = 32, glow = false }: { size?: number; glow?: boolean }) {
  const id = useId().replace(/:/g, "");
  // Круг 6: глянцевый шар — «стоковый ИИ-шар». Свой знак — монограмма: первая буква имени продукта шрифтом с
  // засечками (тем же, что приветствие) в скруглённом квадрате с переливом бирюзы в глубокий синий. Имя продукта
  // ещё не выбрано — буква берётся из настройки PRODUCT_NAME.
  const letter = (config.productName.trim()[0] ?? "П").toUpperCase();
  return (
    <svg className="assistant-mark" data-glow={glow ? "true" : undefined} width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={`am-${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" className="assistant-mark__hi" />
          <stop offset="1" className="assistant-mark__lo" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="38" height="38" rx="11" fill={`url(#am-${id})`} />
      <text className="assistant-mark__letter" x="20" y="28.5" textAnchor="middle">
        {letter}
      </text>
    </svg>
  );
}

/** Карта банка — нарисованный предмет (docs/17, шаг 4): поле с переливом, знак банка, скрытый номер, своя отметка. */
export function CardArt({ last4 = "4821", width = 132 }: { last4?: string; width?: number }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg className="card-art" width={width} height={Math.round(width * 0.63)} viewBox="0 0 132 83" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={`ca-${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" className="card-art__hi" />
          <stop offset="1" className="card-art__lo" />
        </linearGradient>
      </defs>
      <rect width="132" height="83" rx="10" fill={`url(#ca-${id})`} />
      <rect className="card-art__shine" x="-20" y="-40" width="60" height="180" rx="30" transform="rotate(35)" />
      <rect className="card-art__chip" x="14" y="28" width="18" height="14" rx="3" />
      <path className="card-art__mark" d="M110 12h3v2.400h2V12h3v2.400h2V12h3v5.600l-1.600 1.600V26h-3.200v-3.800a1.600 1.600 0 0 0-3.200 0V26h-3.200v-6.800L110 17.600z" />
      <text className="card-art__num" x="14" y="66">•• {last4}</text>
      <circle className="card-art__dot" cx="108" cy="64" r="6" />
      <circle className="card-art__dot card-art__dot--b" cx="116" cy="64" r="6" />
    </svg>
  );
}

/** Щит для «Похоже на обман» — предмет вместо значка «минус в круге» (круг 2: ⊖ читается как «удалить»). */
export function ShieldArt({ size = 48 }: { size?: number }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg className="shield-art" width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={`sa-${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="shield-art__hi" />
          <stop offset="1" className="shield-art__lo" />
        </linearGradient>
      </defs>
      <path fill={`url(#sa-${id})`} d="M24 3 41 9.500v12.200C41 33 33.800 41.600 24 45 14.200 41.600 7 33 7 21.700V9.500z" />
      <rect className="shield-art__mark" x="21.800" y="13" width="4.400" height="16" rx="2.200" />
      <circle className="shield-art__mark" cx="24" cy="35" r="2.600" />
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
          <span className="bank-switch__name">{compact ? bankName(bank) : bankDative(bankName(bank))}</span>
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
