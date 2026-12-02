// Показ на двух ноутбуках (запись человека 02.12 11:15, блок 4). Страница `/qr` открывается сотрудником на экране
// ноутбука: крупный QR сайта — жюри наводит телефон, выбирает банк, «Войти как» — и у каждого своя копия данных, у всех
// вначале одинаковая. Ниже — два входа «с чистого листа» для самих ноутбуков: прежний вход этой вкладки забывается,
// новый вход — новая копия данных клиента по умолчанию (банк ничего не переписывает, сброс — это новая копия).
import "./site-home.css";

const SITE = "pomoshnik-production.up.railway.app";

function fresh(to: string) {
  // вход этой вкладки забыт целиком: и банк из ТЗ, и свои банки; новая страница — новый вход, новая копия данных
  sessionStorage.clear();
  window.location.assign(to);
}

export function QrPage() {
  return (
    <main className="sh sh--qr">
      <header className="sh__head">
        <span className="sh__mark" aria-hidden="true" />
        <div>
          <h1>Наведите камеру телефона</h1>
          <p>Выберите банк и «Войти как» — у каждого своя копия данных, у всех вначале одинаковая.</p>
        </div>
      </header>
      <div className="sh__qr">
        <img src="/qr/site.svg" alt={`QR-код сайта ${SITE}`} width={360} height={360} />
        <p className="sh__url">{SITE}</p>
      </div>
      <h2 className="sh__cap">Для ноутбуков показа — с чистого листа</h2>
      <div className="sh__ours">
        <button type="button" className="sh__bank" onClick={() => fresh("/tz")}>
          <strong>Бизнес-кабинет (банк из ТЗ)</strong>
          <span>Новый вход: выберите «Васин» — данные по умолчанию, разговор пустой</span>
          <span className="sh__go">Открыть с чистого листа</span>
        </button>
        <button type="button" className="sh__bank" data-bank="a" onClick={() => fresh("/login?bank=a")}>
          <strong>Вежа</strong>
          <span>Новый вход: «Войти как» — своя копия готового клиента</span>
          <span className="sh__go">Открыть с чистого листа</span>
        </button>
      </div>
      <footer className="sh__foot">
        <p>Прототип для Space Hackathon with VADAROD. Все люди, компании и счета вымышлены.</p>
      </footer>
    </main>
  );
}
