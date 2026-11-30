import { Icon } from "../components/Icon";
import { Panel } from "../money/parts";
import { t } from "../texts";
import { recognizer } from "./speech";
import type { Voice } from "./useVoice";
import "./voice.css";

/** Микрофон и «стоп» — в той же манере, что остальные значки: сетка 24, линия 1,75, цвет текста кнопки. */
function VoiceIcon({ on }: { on: boolean }) {
  return (
    <svg className="icon" width={20} height={20} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {on ? (
        <rect x="7.5" y="7.5" width="9" height="9" rx="2" fill="currentColor" />
      ) : (
        <>
          <rect x="9" y="3.500" width="6" height="10.500" rx="3" />
          <path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v2.700M9 20.700h6" />
        </>
      )}
    </svg>
  );
}

/** Кнопка в поле ввода. Стоит на одном месте, слушает она или нет: второе нажатие туда же останавливает запись. */
export function VoiceButton({ voice, disabled }: { voice: Voice; disabled?: boolean }) {
  if (!voice.supported) return null;
  const label = t(voice.on ? "voice.stop_record" : "voice.start");
  return (
    <button
      type="button"
      className="composer__attach voice-button"
      data-state={voice.on ? voice.state : undefined}
      onClick={voice.toggle}
      onKeyDown={(e) => {
        if (e.repeat) e.preventDefault(); // зажатый Enter не включает и не выключает запись по кругу
      }}
      disabled={disabled}
      aria-label={label}
      title={voice.on ? t("voice.stop_hint") : `${label}. ${t("voice.note")}`}
    >
      <VoiceIcon on={voice.on} />
    </button>
  );
}

/**
 * Что сейчас с записью — строкой у поля: «Слушаю» и «Остановить», «Проверьте и отправьте» или честная причина, почему голоса
 * нет. То же самое вслух: экранный диктор читает скрытую строку, она в разметке всегда.
 */
export function VoiceLine({ voice }: { voice: Voice }) {
  const { state, on, stop } = voice;
  if (!voice.supported) return null;
  const shown = state !== "off" && state !== "stopped";
  return (
    <>
      <p className="visually-hidden" role="status" aria-live="polite">
        {state === "off" ? "" : t(`voice.live.${state}`)}
      </p>
      {shown ? (
        <div className="voice-line" data-state={state}>
          {on ? <span className="voice-line__dot" aria-hidden="true" /> : <Icon name={state === "recognized" ? "check" : "info"} size={20} />}
          <p className="voice-line__state">{t(`voice.${state}`)}</p>
          {on ? <p className="voice-line__note">{t(state === "starting" ? "voice.starting_note" : "voice.note")}</p> : null}
          {on ? (
            <button
              type="button"
              className="button button--text button--sm voice-line__stop"
              onClick={(e) => {
                // кнопка сейчас исчезнет: фокус — на микрофон, а не в начало страницы
                const mic = e.currentTarget.form?.querySelector<HTMLButtonElement>(".voice-button");
                stop();
                mic?.focus();
              }}
            >
              {t("voice.stop")}
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  );
}

/** «Как это работает»: кто распознаёт речь, куда уходит звук, умеет ли этот браузер. */
export function VoiceHowItWorks() {
  const supported = recognizer() !== null;
  return (
    <Panel id="caps-voice" title={t("voice.how.title")} sub={t(supported ? "voice.how.here" : "voice.unsupported")}>
      <ul className="voice-how">
        <li>{t("voice.note")}</li>
        <li>{t("voice.how.sound")}</li>
        <li>{t("voice.how.browser")}</li>
        <li>{t("voice.how.sends")}</li>
        <li>{t("voice.how.sign")}</li>
      </ul>
    </Panel>
  );
}
