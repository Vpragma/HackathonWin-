import { Icon } from "../components/Icon";
import { setTheme, useTheme } from "../design/theme";
import { t } from "../texts";

/**
 * Переключатель темы — «таблетка» из двух положений, на виду в шапке (docs/12, раздел 2).
 * Смена мгновенная: меняется атрибут на <html>, а не набор стилей; выбор запоминается.
 */
export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const theme = useTheme();
  return (
    <div className="theme-toggle" role="group" aria-label={t("theme.label")} data-compact={compact ? "true" : undefined}>
      <button
        type="button"
        className="theme-toggle__item"
        aria-pressed={theme === "light"}
        title={t("theme.light")}
        onClick={() => setTheme("light")}
      >
        <Icon name="sun" size={18} />
        <span className="visually-hidden">{t("theme.light")}</span>
      </button>
      <button
        type="button"
        className="theme-toggle__item"
        aria-pressed={theme === "dark"}
        title={t("theme.dark")}
        onClick={() => setTheme("dark")}
      >
        <Icon name="moon" size={18} />
        <span className="visually-hidden">{t("theme.dark")}</span>
      </button>
    </div>
  );
}
