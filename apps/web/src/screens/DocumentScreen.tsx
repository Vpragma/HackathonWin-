import { Link, useParams } from "react-router";
import { sectionName } from "../bankb/look";
import { Icon } from "../components/Icon";
import { SignatureCard } from "../sign/SignatureCard";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";

/**
 * Документ по номеру: карточка подписи или путь документа. Сюда ведёт pending_action.card_url из Telegram,
 * голоса и внешнего агента: подписать можно только здесь, в интерфейсе банка.
 */
export function DocumentScreen() {
  const { session } = useSession();
  const { ask, bankChanged } = useShell();
  const { id = "" } = useParams();
  if (!session) return null;
  return (
    <div className="page doc7">
      <main className="page__main">
        <p className="page__back">
          <Link to="/documents">
            <Icon name="chevron-right" size={16} className="icon--back" />
            {sectionName("/documents", t("nav.payments_documents"))}
          </Link>
        </p>
        <SignatureCard documentId={id} onBankChanged={bankChanged} onAsk={ask} />
      </main>
    </div>
  );
}
