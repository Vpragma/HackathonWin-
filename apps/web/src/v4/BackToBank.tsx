import { Link, useLocation } from "react-router";
import { Icon } from "../components/Icon";
import { useNarrow } from "../components/useNarrow";
import { t } from "../texts";

/** «Назад» в разделах банка на телефоне: стрелка в строке заголовка. На компьютере разделы — в колонке слева, стрелки нет. */
export function BackToBank({ to = "/bank" }: { to?: string }) {
  const narrow = useNarrow();
  const { pathname } = useLocation();
  if (!narrow || pathname === to) return null; // на самом «Обзоре» возвращаться некуда
  return (
    <Link to={to} className="back4" aria-label={t("actions.back")}>
      <Icon name="arrow-right" size={22} />
    </Link>
  );
}
