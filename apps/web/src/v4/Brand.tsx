import { BankSign } from "../v7/marks";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { bankDative, bankName, currentBank, type BankId } from "../bankChoice";
import { BankMark, Icon } from "../components/Icon";
import { go } from "../session/go";
import { isGuest } from "../session/guest";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";
import { Art } from "./Art";
import { assistantName, faceOf, useFace, type FaceId } from "./face";

/**
 * Знак помощника — нарисованная плитка его лица (12.16): ключ, перо или искра. Готов к вставке где угодно: `size` —
 * сторона самой плитки (тень и поля файла выходят за неё); мельче 20 px — один рисунок цветом текста. Файл стоит фоном, а
 * не кодом в странице: у файлов одинаковые имена градиентов. `face` — показать чужое лицо (выбор лица в меню).
 */
export function AssistantMark({ size = 32, glow = false, face: shown }: { size?: number; glow?: boolean; face?: FaceId }) {
  const mine = useFace();
  const face = shown ? faceOf(shown) : mine;
  if (size < 20) {
    return (
      <span
        className="assistant-glyph"
        aria-hidden="true"
        style={{ width: size, height: size, maskImage: `url("${face.glyph}")`, WebkitMaskImage: `url("${face.glyph}")` }}
      />
    );
  }
  return (
    <span className="assistant-mark" data-glow={glow ? "true" : undefined} aria-hidden="true" style={{ width: size, height: size }}>
      <span className="assistant-mark__pic" style={{ backgroundImage: `url("${face.mark}")` }} />
    </span>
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

/** Имя помощника рядом со знаком; `sub` — строкой под именем: «ИИ-помощник», «подключён к Банку Вежа». */
export function AssistantName({ size = 32, sub }: { size?: number; sub?: ReactNode }) {
  const face = useFace();
  return (
    <span className="assistant-name">
      <AssistantMark size={size} />
      <span className="assistant-name__who">
        <span className="assistant-name__text">{assistantName(face.id)}</span>
        {sub ? <span className="assistant-name__sub">{sub}</span> : null}
      </span>
    </span>
  );
}

/**
 * «Подключён к: Банк Вежа ▾» — помощник подключается к банку, а не живёт в нём (docs/17, «Продукт», п. 2). В списке —
 * второй банк: переход в него — новый вход (пропуск выдаёт сам банк), разговор и данные не смешиваются. Гость прежнего банка
 * ждёт до «Выйти»: вернулся — он же, с черновиками и разговором. На телефоне — строкой под именем помощника, как «Всегда на связи» у образца чата.
 */
export function BankSwitch({ compact = false }: { compact?: boolean }) {
  const { session, switchBank } = useSession();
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
    go(await switchBank(id));
  }

  return (
    <div className="bank-switch" ref={box} data-compact={compact ? "true" : undefined}>
      <button type="button" className="bank-switch__button" aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen((v) => !v)}>
        {compact ? null : <BankPicture bank={bank} />}
        {/* на красном столе плитка знака сливалась в белый квадрат: там — тот же знак рисунком, без плитки */}
        {!compact && bank === "b" ? <BankSign bank="b" size={32} className="bank-switch__plain" /> : null}
        <span className="bank-switch__text">
          <span className="bank-switch__label">{compact ? t("v6.connected") : t("v4.connected_to")}</span>
          <span className="bank-switch__name">{bankDative(bankName(bank))}</span>
        </span>
        <Icon name="chevron-down" size={16} />
      </button>
      {open ? (
        <div className="bank-switch__menu" role="menu">
          <p className="bank-switch__hint">{t(isGuest(session?.client.id) ? "v4.connected_hint_guest" : "v4.connected_hint")}</p>
          {(["a", "b"] as BankId[]).map((id) => (
            <button key={id} type="button" role="menuitemradio" aria-checked={id === bank} className="bank-switch__item" onClick={() => void switchTo(id)}>
              <BankPicture bank={id} />
              <span>{bankName(id)}</span>
              {id === bank ? <Icon name="check" size={18} /> : <span className="bank-switch__go">{t("v4.connect")}</span>}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Предмет банка: у «Вежи» — башня из рисунков штаба, у второго банка — его знак. */
export function BankPicture({ bank, size = 40 }: { bank: BankId; size?: number }) {
  return bank === "a" ? <Art name="tower" size={size} /> : <BankMark bank={bank} size={Math.round(size * 0.8)} />;
}
