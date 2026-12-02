// Сайт по ссылке: корневой адрес — три банка отдельными входами (запись человека 02.12 07:40, Г). Первым и крупно —
// банк из ТЗ (оболочка /tz); ниже — «Вежа» и «Брама»: тот же помощник на другом банке с другим форматом API. Вход в каждый
// банк — свой экран «Войти как» со списком клиентов, у каждого посетителя своя копия данных.
import { Link, useNavigate } from "react-router";
import { chooseBank, type BankId } from "../bankChoice";
import { config } from "../config";
import { useSite } from "./useSite";
import "./site-home.css";

const OURS: { id: BankId; name: string; note: string }[] = [
  { id: "a", name: config.bankName, note: "Тот же помощник, другой банк и другой формат API" },
  { id: "b", name: config.bankBName, note: "Тот же помощник, третий банк со своими правилами и API" },
];

export function SiteHome() {
  const navigate = useNavigate();
  const site = useSite();
  const enter = (id: BankId) => {
    chooseBank(id);
    navigate(`/login?bank=${id}`);
  };
  return (
    <main className="sh">
      <header className="sh__head">
        <span className="sh__mark" aria-hidden="true" />
        <div>
          <h1>Помощник для бизнеса в чате банка</h1>
          <p>Готовит операции, объясняет и проверяет. Подписываете только вы.</p>
        </div>
      </header>

      <Link to="/tz" className="sh__main">
        <span className="sh__tag">Банк из задания хакатона</span>
        <strong>Бизнес-кабинет</strong>
        <span>Приложение по образцу банка-организатора, данные и API из ТЗ, помощник — вкладкой по центру.</span>
        <span className="sh__go">Выбрать клиента и войти</span>
      </Link>

      <h2 className="sh__cap">Универсальность: тот же помощник в других банках</h2>
      <div className="sh__ours">
        {OURS.map((b) => (
          <button key={b.id} type="button" className="sh__bank" data-bank={b.id} onClick={() => enter(b.id)}>
            <strong>{b.name}</strong>
            <span>{b.note}</span>
            <span className="sh__go">Выбрать клиента и войти</span>
          </button>
        ))}
      </div>
      <Link to="/two-banks" className="sh__link">
        Два банка — один помощник: один вопрос, два формата API
      </Link>

      <footer className="sh__foot">
        <p>Прототип для Space Hackathon with VADAROD. Все люди, компании и счета вымышлены.</p>
        {site.staff ? (
          <a href="/admin" className="sh__staff">
            Вход сотрудника банка
          </a>
        ) : null}
      </footer>
    </main>
  );
}
