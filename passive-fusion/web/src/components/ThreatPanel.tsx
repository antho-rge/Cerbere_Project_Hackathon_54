import { useState } from "react";
import { fmt, fmtMHz, fmtRange, isNum, VERDICT_TEXT } from "../lib/format";
import { postJson } from "../lib/live";
import { useFeed } from "../lib/store";
import { Panel } from "./Panel";

function Readout({ label, value, unit, tone }: { label: string; value: string; unit?: string; tone?: string }) {
  return (
    <div className={"readout " + (tone ?? "")}>
      <div className="readout-label">{label}</div>
      <div className="readout-value">
        {value}
        {unit && value !== "—" && <span className="unit">{unit}</span>}
      </div>
    </div>
  );
}

export function ThreatPanel() {
  const linkOk = useFeed((s) => s.linkOk);
  const st = useFeed((s) => (s.linkOk ? s.last?.state ?? null : null));
  const overrange = useFeed((s) => s.last?.spectrum?.overrange === true);
  const [resetting, setResetting] = useState(false);

  const v = st?.verdict;
  const vt = !linkOk
    ? { title: "LIAISON PERDUE", sub: "connexion au serveur de fusion…" }
    : (v && VERDICT_TEXT[v]) || { title: "EN ATTENTE", sub: "aucun état reçu" };
  const tone = !linkOk ? "v-unknown" : v ? "v-" + v : "v-unknown";

  const r = st?.range_m, s = st?.range_sigma_m;
  // The verdict drives the panel (§7.12 rule 2). While a track is ending (verdict "none" but a range still
  // there) the range is only a leftover: shown small and labelled as such, never as a live distance.
  const stale = v === "none" && isNum(r);
  const live = !stale && isNum(r);
  const ap = st?.approaching, vr = st?.v_radial_mps, eta = st?.eta_s;

  async function reset() {
    setResetting(true);
    try {
      await postJson("/api/track/reset", {});
    } catch {
      /* the next state push tells the truth anyway */
    } finally {
      setResetting(false);
    }
  }

  return (
    <Panel code="01" title="MENACE" className={"threat " + tone}>
      <div className="verdict">
        <div className="verdict-title">{vt.title}</div>
        <div className="verdict-sub">{vt.sub}</div>
      </div>

      <div className="range">
        <div className="range-label">DISTANCE</div>
        {live ? (
          <div className="range-value">
            <span className="range-num">{fmtRange(r)}</span>
            <span className="range-unit">m</span>
            {isNum(s) && <span className="range-sigma">±{fmtRange(s)}</span>}
          </div>
        ) : (
          <div className="range-value empty">
            <span className="range-num">---</span>
          </div>
        )}
        {stale && <div className="range-stale">dernière estimation : {fmtRange(r)} m</div>}
        {live && ap === true && (
          <div className="motion approach">
            ▼ APPROCHE{isNum(vr) && ` ${fmt(Math.abs(vr), 1)} m/s`}
            {isNum(eta) && <span className="eta">T−{fmt(eta, 0)} s</span>}
          </div>
        )}
        {live && ap === false && (
          <div className="motion away">▲ ÉLOIGNEMENT{isNum(vr) && ` ${fmt(Math.abs(vr), 1)} m/s`}</div>
        )}
        {live && st?.status === "coasting" && <div className="tag-coast">ESTIMATION SANS MESURE RÉCENTE</div>}
      </div>

      <div className="readouts">
        <Readout label="PASSIF" value={fmtRange(st?.passive_range_m)} unit="m" tone="amber" />
        <Readout label="RADAR" value={fmtRange(st?.radar_range_m)} unit="m" tone="cyan" />
        <Readout label="FRÉQ." value={fmtMHz(st?.f_center_hz, 0)} unit="MHz" />
      </div>

      {overrange && <div className="warn-strip">⚠ SATURATION DU RÉCEPTEUR</div>}

      <div className="threat-foot">
        <button type="button" className="btn ghost" onClick={reset} disabled={resetting || !linkOk}>
          RÉINIT. PISTE
        </button>
      </div>
    </Panel>
  );
}
