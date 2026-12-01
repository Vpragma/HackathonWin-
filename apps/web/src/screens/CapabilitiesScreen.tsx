import type { Capabilities, CapabilityOperation } from "../api/agent";
import { Loaded, Panel } from "../money/parts";
import { useLoad } from "../money/useLoad";
import { useShell } from "../shell/ShellContext";
import { BackToBank } from "../v4/BackToBank";
import { hasText, t } from "../texts";
import { Duo } from "../v4/Duo";
import { VoiceHowItWorks } from "../voice/Voice";

/** Операции по разделам каталога, в порядке номеров. */
export function bySection(operations: CapabilityOperation[]): { section: string; rows: CapabilityOperation[] }[] {
  const groups = new Map<string, CapabilityOperation[]>();
  for (const op of [...operations].sort((a, b) => a.catalog_no - b.catalog_no)) {
    const key = op.section || t("capabilities.other_section");
    groups.set(key, [...(groups.get(key) ?? []), op]);
  }
  return [...groups.entries()].map(([section, rows]) => ({ section, rows }));
}

/** Сколько операций какого класса. «Отправляют деньги сами» — всё, что не чтение и не черновик: их быть не должно. */
export function countByRisk(operations: CapabilityOperation[]): { total: number; read: number; draft: number; execute: number } {
  const read = operations.filter((op) => op.risk === "READ").length;
  const draft = operations.filter((op) => op.risk === "DRAFT").length;
  return { total: operations.length, read, draft, execute: operations.length - read - draft };
}

function modelName(id: string): string {
  const key = `capabilities.models.${id}`;
  return hasText(key) ? t(key) : id;
}

function channelName(id: string): string {
  const key = `capabilities.channels.${id}`;
  return hasText(key) ? t(key) : id;
}

/**
 * «Что умеет помощник» (BACKLOG 3.10, «Карта возможностей»): все операции, банки, каналы и модель на одном экране.
 * Данные — из реестра операций помощника (GET /v1/capabilities), а не из текста: что в реестре, то и на экране.
 * Пример рядом с операцией — кнопка: фраза уходит помощнику.
 */
export function CapabilitiesScreen() {
  const { ask } = useShell();
  const caps = useLoad<Capabilities>((api, token) => api.agent.capabilities(token), []);

  return (
    <div className="page caps7">
      <main className="page__main page__main--wide">
        <div className="page__head">
          <BackToBank />
          <h1 className="page__title">{t("capabilities.title")}</h1>
        </div>
        <p className="page__lead">{t("capabilities.lead")}</p>

        <Loaded state={caps.state} reload={caps.reload}>
          {(data) => {
            const counts = countByRisk(data.operations);
            return (
              <>
                <section className="card caps__counts p7-scope" aria-label={t("capabilities.counts_label")}>
                  <dl className="caps__grid">
                    <div>
                      <dt>{t("capabilities.count_total")}</dt>
                      <dd className="num">{counts.total}</dd>
                    </div>
                    <div>
                      <dt>{t("capabilities.count_read")}</dt>
                      <dd className="num">{counts.read}</dd>
                    </div>
                    <div>
                      <dt>{t("capabilities.count_draft")}</dt>
                      <dd className="num">{counts.draft}</dd>
                    </div>
                    <div data-zero={counts.execute === 0 ? "true" : undefined}>
                      <dt>{t("capabilities.count_execute")}</dt>
                      <dd className="num">{counts.execute}</dd>
                    </div>
                  </dl>
                  <div className="caps__note">
                    <Duo name="shield" size={32} />
                    <p>{t("capabilities.execute_note")}</p>
                  </div>
                </section>

                <Panel id="caps-works-with" title={t("capabilities.works_with")} sub={t("capabilities.works_with_sub")}>
                  <dl className="caps__with">
                    <div>
                      <dt>{t("capabilities.banks")}</dt>
                      <dd>
                        <ul className="caps__tags">
                          {data.banks.map((bank) => (
                            <li key={bank.id} className="caps__tag" data-active={bank.active ? "true" : undefined}>
                              {bank.name ?? bank.id}
                              {bank.active ? <span className="caps__here">{t("capabilities.bank_here")}</span> : null}
                            </li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                    <div>
                      <dt>{t("capabilities.channels_title")}</dt>
                      <dd>
                        <ul className="caps__tags">
                          {data.channels.map((id) => (
                            <li key={id} className="caps__tag">
                              {channelName(id)}
                            </li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                    <div>
                      <dt>{t("capabilities.models_title")}</dt>
                      <dd>
                        <ul className="caps__tags">
                          {data.models.map((model) => (
                            <li key={model.id} className="caps__tag">
                              {modelName(model.id)}
                            </li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                  </dl>
                </Panel>

                <VoiceHowItWorks />

                {bySection(data.operations).map(({ section, rows }, index) => (
                  <Panel key={section} id={`caps-section-${index}`} title={section} sub={t("capabilities.section_count", { count: String(rows.length) })}>
                    <ul className="caps__ops">
                      {rows.map((op) => (
                        <li key={op.name} className="caps__op" data-off={op.enabled && op.available !== false ? undefined : "true"}>
                          <span className="caps__no num">{op.catalog_no}</span>
                          <span className="caps__main">
                            <span className="caps__title">{op.title}</span>
                            <span className="caps__kind" data-risk={op.risk}>
                              {t(op.risk === "READ" ? "capabilities.kind_read" : "capabilities.kind_draft")}
                              {op.enabled ? "" : ` · ${t("capabilities.disabled")}`}
                              {op.available === false ? ` · ${t("bankb.absent")}` : ""}
                            </span>
                          </span>
                          {op.example && op.available !== false ? (
                            <button type="button" className="chip caps__example" onClick={() => ask(op.example)} title={t("capabilities.ask_hint")}>
                              {op.example}
                            </button>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  </Panel>
                ))}
              </>
            );
          }}
        </Loaded>
      </main>
    </div>
  );
}
