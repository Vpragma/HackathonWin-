import { Link, useParams } from "react-router";
import { AppHeader } from "../components/AppHeader";
import { PhoneWindow } from "../sign/PhoneWindow";
import { SignatureCard } from "../sign/SignatureCard";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

/**
 * Документ по номеру: карточка подписи или путь документа. Сюда ведёт pending_action.card_url из Telegram,
 * голоса и внешнего агента: подписать можно только здесь, в интерфейсе банка.
 */
export function DocumentScreen() {
  const { session, logout } = useSession();
  const { id = "" } = useParams();
  if (!session) return null;
  return (
    <div className="page">
      <AppHeader client={session.client} onLogout={() => void logout()} />
      <main className="page__main">
        <p>
          <Link to="/">{t("actions.back")}</Link>
        </p>
        <SignatureCard documentId={id} />
      </main>
      <PhoneWindow />
    </div>
  );
}
