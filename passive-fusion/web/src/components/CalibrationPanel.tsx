import { useEffect, useRef, useState } from "react";
import { dbm, errorText, fmt, isNum, signed } from "../lib/format";
import { postJson, refreshCalibration } from "../lib/live";
import { useFeed } from "../lib/store";
import type { CalModel } from "../lib/types";
import { Btn } from "./Panel";
import { Section } from "./Drawer";

// Drives /api/calibration*: hover the drone at known slant ranges, 15 s per point.
const FIT_LABELS: Record<string, string> = {
  default: "modèle par défaut",
  p0: "P0 seul, n fixé à 2",
  "p0+n": "P0 et n ajustés",
  "p0+n(clamped)": "P0 et n ajustés, n borné",
};
const CAL_SECONDS = 15;
const N_OK: [number, number] = [1.8, 3.0]; // §10.6: expected n range
const RESIDUAL_WARN_DB = 6; // a point this far from the fitted model is flagged
const PRESETS = [20, 50, 100];

type Msg = { text: string; kind: "ok" | "err" | "busy" } | null;

function modelPower(m: CalModel | undefined, r: number): number | null {
  if (!m || !isNum(m.p0_dbm) || !isNum(m.n) || !isNum(r) || r <= 0) return null;
  const d0 = isNum(m.d0_m) && m.d0_m > 0 ? m.d0_m : 1;
  return m.p0_dbm - 10 * m.n * Math.log10(r / d0);
}

export function CalibrationPanel() {
  const models = useFeed((s) => s.models);
  const liveF = useFeed((s) => s.last?.state?.f_center_hz);
  const [band, setBand] = useState<string | null>(null);
  const [ground, setGround] = useState("20");
  const [alt, setAlt] = useState("10");
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState(0);
  const [msg, setMsg] = useState<Msg>(null);
  const [confirming, setConfirming] = useState(false);
  const noRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    refreshCalibration();
  }, []);
  useEffect(() => {
    if (confirming) noRef.current?.focus();
  }, [confirming]);

  const bands = models?.bands ?? {};
  const keys = Object.keys(bands);
  // prefer the selected band, then the one being detected, then one that already has points
  const live = isNum(liveF) ? (liveF < 4e9 ? "2g4" : "5g8") : null; // same split as pf.config.band_key
  const cur =
    (band && band in bands ? band : null) ??
    (live && live in bands ? live : null) ??
    keys.find((k) => bands[k].points?.length) ??
    keys[0] ??
    null;

  const g = parseFloat(ground), a = parseFloat(alt);
  const inputsOk = isNum(g) && isNum(a) && g >= 0 && a >= 0 && (g > 0 || a > 0);
  const slant = inputsOk ? Math.hypot(g, a) : null;

  async function measure(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!inputsOk) {
      setMsg({ text: "Distance au sol et altitude invalides (positives, au moins une non nulle).", kind: "err" });
      return;
    }
    setBusy(true);
    setConfirming(false);
    setMsg({ text: `Mesure à ${fmt(slant, 1)} m (oblique) : garder le drone immobile.`, kind: "busy" });
    const t0 = performance.now();
    const tick = () => setLeft(Math.ceil(CAL_SECONDS - (performance.now() - t0) / 1000));
    tick();
    const timer = setInterval(tick, 250);
    try {
      const r = await fetch("/api/calibration/point", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ground_m: g, alt_m: a, seconds: CAL_SECONDS }),
      });
      if (r.status === 409) {
        const body = await r.json().catch(() => null);
        const count = body?.count;
        if (body?.busy === true)
          setMsg({ text: "Une mesure est déjà en cours (autre onglet ou poste) : attendre sa fin, puis recommencer.", kind: "busy" });
        else
          setMsg({
            text:
              "Pas assez de messages passifs détectés" +
              (isNum(count) ? ` (${count} reçu${count > 1 ? "s" : ""}, il en faut au moins 5)` : "") +
              ". Vérifier que le capteur PASSIF est vert et que le drone émet, puis recommencer.",
            kind: "err",
          });
      } else if (!r.ok) {
        const t = await errorText(r);
        setMsg({ text: `Échec de la mesure (${r.status})${t ? " : " + t : ""}.`, kind: "err" });
      } else {
        const j = await r.json();
        const p = j?.point, m = j?.model;
        if (j?.band) setBand(j.band);
        setMsg({
          text:
            `Point ajouté (bande ${j?.band}) : ${fmt(p?.range_m, 1)} m, ${dbm(p?.p_dbm)} ± ${fmt(p?.p_std_db, 1)} dB ` +
            `sur ${p?.n_samples} messages. Modèle : P0 ${dbm(m?.p0_dbm)}, n ${fmt(m?.n, 2)}.`,
          kind: "ok",
        });
      }
    } catch {
      setMsg({ text: "Serveur injoignable pendant la mesure.", kind: "err" });
    } finally {
      clearInterval(timer);
      setBusy(false);
      await refreshCalibration();
    }
  }

  async function doReset() {
    setConfirming(false);
    if (!cur || busy) return;
    try {
      const r = await postJson("/api/calibration/reset", { band: cur });
      setMsg(
        r.ok
          ? { text: `Bande ${cur} réinitialisée : modèle par défaut.`, kind: "ok" }
          : { text: `Réinitialisation refusée (${r.status})${r.json?.error ? " : " + r.json.error : ""}.`, kind: "err" },
      );
    } catch {
      setMsg({ text: "Serveur injoignable.", kind: "err" });
    }
    await refreshCalibration();
  }

  const entry = cur ? bands[cur] : null;
  const m = entry?.model;
  const pts = entry?.points ?? [];
  const res = pts.map((p) => {
    const e = modelPower(m, p.range_m);
    return isNum(e) && isNum(p.p_dbm) ? p.p_dbm - e : null;
  });
  const rv = res.filter(isNum);
  const rms = rv.length ? Math.sqrt(rv.reduce((s, v) => s + v * v, 0) / rv.length) : null;
  const fit = m?.fit || "default";
  let warn: string | null = null;
  if (rv.length >= 2 && isNum(rms) && rms >= 4) warn = "résidu élevé (attendu sous 4 dB) : un point est peut-être aberrant";
  if (fit.startsWith("p0+n") && isNum(m?.n) && (m!.n < N_OK[0] || m!.n > N_OK[1]))
    warn = `n hors de la plage attendue (${fmt(N_OK[0], 1)} à ${fmt(N_OK[1], 1)}) : réinitialiser la bande et recommencer`;

  return (
    <>
      <Section title="NOUVEAU POINT">
        <p className="hint">Drone en stationnaire, antenne fixe. Paliers conseillés : 20, 50 puis 100 m au sol, altitude 10 m.</p>
        <form className="cal-form" onSubmit={measure} autoComplete="off">
          <div className="row">
            <label className="field small">
              <span>Sol (m)</span>
              <input type="number" min="0" max="5000" step="0.5" value={ground} onChange={(e) => setGround(e.target.value)} required />
            </label>
            <label className="field small">
              <span>Altitude (m)</span>
              <input type="number" min="0" max="1000" step="0.5" value={alt} onChange={(e) => setAlt(e.target.value)} required />
            </label>
            <div className="chips">
              {PRESETS.map((p) => (
                <button key={p} type="button" className={"chip " + (g === p ? "on" : "")} onClick={() => setGround(String(p))}>
                  {p} m
                </button>
              ))}
            </div>
          </div>
          <div className="row">
            <span className="dim">oblique {slant !== null ? fmt(slant, 1) + " m" : "—"}</span>
            <Btn type="submit" kind="accent" disabled={busy}>
              {busy ? (left > 0 ? `MESURE… ${left} s` : "CALCUL…") : `MESURER ${CAL_SECONDS} S`}
            </Btn>
          </div>
        </form>
        {msg && <div className={"msg " + msg.kind} role="status">{msg.text}</div>}
      </Section>

      <Section title="MODÈLE">
        {!keys.length ? (
          <div className="dim">{models ? "Aucune bande connue." : "Calibration indisponible (serveur injoignable ou sans API)."}</div>
        ) : (
          <>
            <div className="chips" role="tablist">
              {keys.map((k) => {
                const n = bands[k].points?.length ?? 0;
                return (
                  <button
                    key={k}
                    type="button"
                    role="tab"
                    aria-selected={k === cur}
                    className={"chip " + (k === cur ? "on" : "")}
                    onClick={() => {
                      setBand(k);
                      setConfirming(false);
                    }}
                  >
                    {k} · {n} pt{n > 1 ? "s" : ""}
                  </button>
                );
              })}
            </div>
            {m && (
              <div className="cal-model">
                <div className="big">
                  P0 {dbm(m.p0_dbm)} · n {fmt(m.n, 2)} · σ {fmt(m.sigma_db, 1)} dB
                </div>
                <div className="row">
                  <span className={"tag " + (m.source === "calibrated" ? "ok" : "")}>{FIT_LABELS[fit] ?? fit}</span>
                  <span className="dim">
                    {isNum(m.d0_m) && `P0 à ${fmt(m.d0_m, 0)} m`}
                    {isNum(rms) && ` · résidu RMS ${fmt(rms, 1)} dB`}
                  </span>
                </div>
                {warn && <div className="msg err">⚠ {warn}</div>}
              </div>
            )}
            <table className="dtable">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Oblique</th>
                  <th>Puissance</th>
                  <th>σ</th>
                  <th>Msg</th>
                  <th>Résidu</th>
                </tr>
              </thead>
              <tbody>
                {!pts.length && (
                  <tr>
                    <td colSpan={6} className="dim">
                      Aucun point mesuré pour cette bande.
                    </td>
                  </tr>
                )}
                {pts.map((p, i) => {
                  const r = res[i];
                  return (
                    <tr key={i} title={isNum(p.t) ? "Mesuré le " + new Date(p.t * 1000).toLocaleString("fr-FR") : undefined}>
                      <td>{i + 1}</td>
                      <td>{isNum(p.range_m) ? fmt(p.range_m, 1) + " m" : "—"}</td>
                      <td>{dbm(p.p_dbm)}</td>
                      <td>{isNum(p.p_std_db) ? fmt(p.p_std_db, 1) : "—"}</td>
                      <td>{isNum(p.n_samples) ? p.n_samples : "—"}</td>
                      <td className={isNum(r) && Math.abs(r) >= RESIDUAL_WARN_DB ? "warn" : ""}>{isNum(r) ? signed(r, 1) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <div className="row end">
              {!confirming ? (
                <Btn kind="danger" disabled={!cur || busy} onClick={() => setConfirming(true)}>
                  RÉINIT. BANDE {cur}
                </Btn>
              ) : (
                <div className="confirm">
                  <span>
                    Effacer {pts.length ? `les ${pts.length} point${pts.length > 1 ? "s" : ""}` : "la calibration"} de la bande {cur} ?
                  </span>
                  <button type="button" className="btn danger solid" onClick={doReset}>
                    OUI, EFFACER
                  </button>
                  <button ref={noRef} type="button" className="btn" onClick={() => setConfirming(false)}>
                    ANNULER
                  </button>
                </div>
              )}
            </div>
          </>
        )}
      </Section>
    </>
  );
}
