import { BACKENDS, fmt, isNum, signed } from "../lib/format";
import { useFeed } from "../lib/store";
import { Section } from "./Drawer";

const SOURCES: [string, string][] = [
  ["rsa", "PASSIF"],
  ["radar", "RADAR"],
];

export function DiagPanel() {
  const last = useFeed((s) => s.last);
  const models = useFeed((s) => s.models);
  const st = last?.state, spec = last?.spectrum, srv = last?.server;

  return (
    <>
      <Section title="CAPTEURS">
        <table className="dtable">
          <thead>
            <tr>
              <th />
              <th>msg/s</th>
              <th>âge</th>
              <th>horloge</th>
              <th>err.</th>
            </tr>
          </thead>
          <tbody>
            {SOURCES.map(([src, name]) => {
              const h = st?.health?.[src];
              const skewBad = isNum(h?.clock_skew_s) && Math.abs(h!.clock_skew_s!) > 0.5;
              return (
                <tr key={src}>
                  <th>{name}</th>
                  <td>{fmt(h?.rate_hz, 1)}</td>
                  <td>{isNum(h?.age_s) ? fmt(h!.age_s, 1) + " s" : "—"}</td>
                  <td className={skewBad ? "warn" : ""}>{isNum(h?.clock_skew_s) ? signed(h!.clock_skew_s, 2) + " s" : "—"}</td>
                  <td>{isNum(h?.errors) ? h!.errors : "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <dl className="kv">
          <dt>Récepteur</dt>
          <dd>{spec?.backend ? BACKENDS[spec.backend] ?? spec.backend : "—"}</dd>
          {spec?.overrange === true && (
            <>
              <dt>Saturation</dt>
              <dd className="warn">OUI — réduire le gain / s'éloigner</dd>
            </>
          )}
        </dl>
      </Section>

      <Section title="MODÈLE DE PROPAGATION">
        <dl className="kv">
          <dt>Décalage P0 appris</dt>
          <dd>
            {isNum(st?.p0_offset_db) ? signed(st!.p0_offset_db, 1) + " dB" : "—"}
            {isNum(st?.p0_offset_sigma_db) && <span className="dim"> ± {fmt(st!.p0_offset_sigma_db, 1)}</span>}
          </dd>
          <dt>Recalages radar</dt>
          <dd>{isNum(st?.p0_updates) ? st!.p0_updates : "—"}</dd>
          {Object.entries(models?.bands ?? {}).map(([band, e]) => (
            <ModelRow key={band} band={band} p0={e.model.p0_dbm} n={e.model.n} src={e.model.source} />
          ))}
        </dl>
      </Section>

      <Section title="SERVEUR">
        <dl className="kv">
          <dt>Datagrammes</dt>
          <dd>{isNum(srv?.datagrams) ? srv!.datagrams : "—"}</dd>
          <dt>Lignes invalides</dt>
          <dd>{isNum(srv?.invalid_lines) ? srv!.invalid_lines : "—"}</dd>
          <dt>Erreurs moteur</dt>
          <dd className={isNum(srv?.engine_errors) && srv!.engine_errors > 0 ? "warn" : ""}>
            {isNum(srv?.engine_errors) ? srv!.engine_errors : "—"}
          </dd>
        </dl>
        <p className="hint">
          Raccourcis : <kbd>S</kbd> SIGINT · <kbd>C</kbd> calibration · <kbd>D</kbd> diagnostic · <kbd>Échap</kbd> fermer
        </p>
      </Section>
    </>
  );
}

function ModelRow(props: { band: string; p0: number; n: number; src?: string }) {
  return (
    <>
      <dt>Bande {props.band}</dt>
      <dd>
        P0 {fmt(props.p0, 1)} dBm · n {fmt(props.n, 2)}{" "}
        <span className={props.src === "calibrated" ? "tag ok" : "tag"}>{props.src === "calibrated" ? "calibré" : "défaut"}</span>
      </dd>
    </>
  );
}
