import { useEffect, useRef, useState } from "react";
import { clampToBounds, nearestChannelName, postChannel, relearnReference, toggleFullSpectrum, useChanUi } from "../lib/channel";
import { buf, reprocess, resetPeak } from "../lib/fftbuf";
import { fmt, fmtMHz, isNum, KINDS, signed, SIGNATURES } from "../lib/format";
import { nearestBin, PLOT_L, PLOT_R } from "../lib/spectrum";
import { setView, useFeed, useView } from "../lib/store";
import type { Emitter, Spectrum } from "../lib/types";
import { Btn, Panel } from "./Panel";
import { axisRef, SpectrumCanvas } from "./SpectrumCanvas";
import { WaterfallCanvas } from "./WaterfallCanvas";

// Short labels for the server's band shortcuts (fft_api.SHORTCUTS); an unknown id shows the server label.
const SHORT: Record<string, string> = { all: "TOUT", "2g4": "2,4", "5g8": "5,8", "6g": "5,9–6,2" };
const FALLBACK = ["all", "2g4", "5g8"].map((id) => ({ id, label: SHORT[id], desc: "", available: true }));

export function setRoi(lo: number | null, hi: number | null) {
  if (!isNum(lo) || !isNum(hi)) setView({ roi: null });
  else {
    const [a, b] = clampToBounds(useFeed.getState().last?.channel, lo, hi);
    setView({ roi: { f_lo_hz: a, f_hi_hz: b } });
  }
  reprocess();
}

function BandChips() {
  const ch = useFeed((s) => s.last?.channel ?? null);
  const busy = useChanUi((s) => s.busy);
  const list = ch?.shortcuts?.length ? ch.shortcuts : FALLBACK;
  return (
    <div className="chips" role="group" aria-label="Bande écoutée">
      {list.map((sc) => (
        <button
          key={sc.id}
          type="button"
          className={"chip " + ((ch?.preset ?? "all") === sc.id ? "on" : "")}
          disabled={busy || sc.available === false}
          onClick={() => postChannel({ preset: sc.id })}
          title={sc.desc || sc.label}
        >
          {SHORT[sc.id] ?? sc.label}
        </button>
      ))}
    </div>
  );
}

function FullSpectrumButton() {
  const ch = useFeed((s) => s.last?.channel ?? null);
  const busy = useChanUi((s) => s.busy);
  const active = Boolean(ch?.full_spectrum);
  const supported = Boolean(ch?.full_spectrum_supported && ch?.control_connected);
  const rb = ch?.receiver_bounds_hz;
  const maxG = Array.isArray(rb) && rb.length === 2 ? fmt(rb[1] / 1e9, rb[1] % 1e9 === 0 ? 0 : 1) : "6,2";
  const label = `0–${maxG} GHz`;
  const title = !supported
    ? "Plein spectre disponible uniquement avec un récepteur réel connecté (RSA306B ou HackRF)"
    : active
      ? "Plein spectre actif : cliquer pour revenir aux bandes drone par défaut"
      : `Scanner tout le spectre disponible (${label})`;
  return (
    <Btn
      id="full-spectrum"
      on={active}
      pressed={active}
      disabled={busy || !supported}
      title={title}
      onClick={async () => {
        if (await toggleFullSpectrum(!active)) resetPeak();
      }}
    >
      {label}
    </Btn>
  );
}

/** Two clicks (no browser dialog): the second within 5 s confirms that the drone is off. */
function RelearnButton() {
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const id = setTimeout(() => setArmed(false), 5000);
    return () => clearTimeout(id);
  }, [armed]);
  return (
    <Btn
      id="relearn"
      kind={armed ? "danger" : undefined}
      className="btn-relearn"
      disabled={busy}
      title={armed ? "Drone et radiocommande éteints ? Cliquer encore pour réapprendre la référence" : "Oublier la référence et en apprendre une nouvelle (drone et radiocommande éteints)"}
      onClick={async () => {
        if (!armed) {
          setArmed(true);
          return;
        }
        setArmed(false);
        setBusy(true);
        if (await relearnReference()) resetPeak();
        setBusy(false);
      }}
    >
      {armed ? "CONFIRMER ?" : "↻ RÉF."}
    </Btn>
  );
}

function Hud({ spec }: { spec: Spectrum | null }) {
  const hoverHz = useView((s) => s.hoverHz);
  const showPeak = useView((s) => s.showPeak);
  const ch = useFeed((s) => s.last?.channel ?? null);
  useFeed((s) => s.rev);
  const arr = axisRef.arr;
  if (isNum(hoverHz) && arr) {
    const i = nearestBin(arr.f, hoverHz);
    const p = arr.p[i], r = arr.ref?.[i];
    const pk = buf.peak && buf.peak.length === arr.f.length ? buf.peak[i] : null;
    const name = nearestChannelName(ch, arr.f[i]);
    return (
      <div className="hud">
        <b>{fmt(arr.f[i] / 1e6, 2)} MHz</b>
        {name && <span className="dim">[{name}]</span>}
        <span>{isNum(p) ? fmt(p, 1) + " dBm" : "—"}</span>
        {isNum(r) && isNum(p) && <span className="dim">Δréf {signed(p - r, 1)} dB</span>}
        {showPeak && isNum(pk) && <span className="dim">max {fmt(pk, 1)}</span>}
      </div>
    );
  }
  const band = spec?.band_hz;
  if (Array.isArray(band) && isNum(band[0]) && isNum(band[1])) {
    const sig = spec?.signature ? SIGNATURES[spec.signature] : undefined;
    const c = (band[0] + band[1]) / 2, bw = Math.abs(band[1] - band[0]);
    return (
      <div className="hud hot">
        {sig && <span className="sig-badge">{sig.toUpperCase()}</span>}
        <b>CIBLE {fmtMHz(c)} MHz</b>
        <span>largeur {fmtMHz(bw)} MHz</span>
        {isNum(spec?.excess_db) && <span>+{fmt(spec!.excess_db, 1)} dB</span>}
        {spec?.kind && <span className="dim">{KINDS[spec.kind] ?? spec.kind}</span>}
      </div>
    );
  }
  return (
    <div className="hud dim">
      {spec?.state === "baseline" ? "apprentissage de la référence…" : "aucune bande suspecte"} · molette : zoom ·
      glisser : ROI
    </div>
  );
}

function RoiBar() {
  const roi = useView((s) => s.roi);
  if (!roi) return null;
  const fc = (roi.f_lo_hz + roi.f_hi_hz) / 2, bw = roi.f_hi_hz - roi.f_lo_hz;
  return (
    <div className="roi-bar" role="region" aria-label="Canal ROI sélectionné">
      <span className="roi-label">
        ROI <b>{fmt(fc / 1e6, 2)} MHz</b> · {fmt(bw / 1e6, 2)} MHz
      </span>
      <div className="roi-actions">
        <Btn onClick={() => setView({ zoom: [roi.f_lo_hz, roi.f_hi_hz] })}>ZOOM</Btn>
        <Btn kind="accent" onClick={() => postChannel({ lo_mhz: roi.f_lo_hz / 1e6, hi_mhz: roi.f_hi_hz / 1e6 })}>
          ÉCOUTER
        </Btn>
        <Btn onClick={() => setView({ drawer: "sigint" })}>ANALYSER</Btn>
        <Btn kind="ghost" onClick={() => setRoi(null, null)} title="Effacer la ROI">
          ✕
        </Btn>
      </div>
    </div>
  );
}

function Contacts({ spec }: { spec: Spectrum | null }) {
  const list = spec?.emitters;
  const others: Emitter[] = Array.isArray(list)
    ? list.filter((e) => e && typeof e === "object" && !e.primary && isNum(e.f_center_hz)).slice(0, 8)
    : [];
  if (!others.length) return null;
  return (
    <div className="contacts">
      <div className="contacts-title">AUTRES ÉMETTEURS ({others.length})</div>
      <ul>
        {others.map((e, k) => {
          const sig = e.signature ? SIGNATURES[e.signature] : undefined;
          const bw = isNum(e.bw_hz) ? Math.max(e.bw_hz, 4e6) : 10e6;
          return (
            <li key={k} className={(e.stale ? "stale" : "") + (sig ? " dji" : "")}>
              <button
                type="button"
                disabled={!!e.stale}
                title="Cibler cet émetteur en ROI"
                onClick={() => setRoi(e.f_center_hz - bw / 2, e.f_center_hz + bw / 2)}
              >
                {sig && <span className="sig-badge">{sig.toUpperCase()}</span>}
                <b>{fmtMHz(e.f_center_hz)}</b>
                <span>{fmtMHz(e.bw_hz)} MHz</span>
                <span>{fmt(e.p_dbm, 1)} dBm</span>
                {isNum(e.excess_db) && <span>+{fmt(e.excess_db, 1)} dB</span>}
                {e.kind && <span className="dim">{KINDS[e.kind] ?? e.kind}</span>}
                {isNum(e.age_s) && <span className="dim">{fmt(e.age_s, 0)} s</span>}
                {e.stale && <span className="dim">perdu</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function SpectrumPanel() {
  const live = useFeed((s) => s.last?.spectrum ?? null);
  const linkOk = useFeed((s) => s.linkOk);
  const serverT = useFeed((s) => s.last?.server?.t);
  const chanMsg = useChanUi((s) => s.msg);
  const chanKind = useChanUi((s) => s.kind);
  const { showPeak, delta, frozen, zoom } = useView();
  const [expanded, setExpanded] = useState(false);
  const stack = useRef<HTMLDivElement>(null);
  const spec = frozen ? buf.frozenSpec : live;

  const fresh = linkOk && !!live && isNum(serverT) && isNum(live.t_rx) && serverT - live.t_rx < 5;
  const baseline = spec?.state === "baseline";
  const prog = spec?.baseline_progress;
  const pct = isNum(prog) ? Math.round(Math.min(Math.max(prog, 0), 1) * 100) : 0;

  // pointer: hover crosshair, ROI drag (spectrum and waterfall share the x layout), wheel zoom
  useEffect(() => {
    const el = stack.current;
    if (!el) return;
    const hzAt = (ev: MouseEvent): number | null => {
      const axis = axisRef.axis;
      if (!axis) return null;
      const rect = el.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      if (x < PLOT_L || x > rect.width - PLOT_R) return null;
      return axis.hzOf(x);
    };
    const move = (ev: PointerEvent) => {
      const hz = hzAt(ev);
      const d = useView.getState().drag;
      if (d && isNum(hz)) {
        setView({ hoverHz: hz, drag: { ...d, curHz: hz, moved: d.moved || Math.abs(hz - d.startHz) > 250e3 } });
      } else setView({ hoverHz: hz });
    };
    const leave = () => {
      if (!useView.getState().drag) setView({ hoverHz: null });
    };
    const down = (ev: PointerEvent) => {
      if (ev.button !== 0) return;
      const hz = hzAt(ev);
      if (!isNum(hz)) return;
      setView({ drag: { startHz: hz, curHz: hz, moved: false } });
      try {
        el.setPointerCapture(ev.pointerId);
      } catch {
        /* ignore */
      }
    };
    const up = (ev: PointerEvent) => {
      const d = useView.getState().drag;
      if (!d) return;
      setView({ drag: null });
      try {
        el.releasePointerCapture(ev.pointerId);
      } catch {
        /* ignore */
      }
      if (d.moved) setRoi(d.startHz, d.curHz);
    };
    const wheel = (ev: WheelEvent) => {
      const hz = hzAt(ev);
      const arr = axisRef.arr;
      if (!isNum(hz) || !arr || arr.f.length < 4) return;
      ev.preventDefault();
      const fMin = arr.f[0], fMax = arr.f[arr.f.length - 1];
      const z = useView.getState().zoom;
      const curLo = z ? z[0] : fMin, curHi = z ? z[1] : fMax, curSpan = curHi - curLo;
      const newSpan = Math.min(fMax - fMin, Math.max(2e6, curSpan * (ev.deltaY < 0 ? 0.7 : 1.45)));
      if (newSpan >= (fMax - fMin) * 0.98) {
        setView({ zoom: null });
        return;
      }
      const ratio = (hz - curLo) / Math.max(curSpan, 1);
      let nLo = hz - ratio * newSpan, nHi = nLo + newSpan;
      if (nLo < fMin) [nLo, nHi] = [fMin, Math.min(fMax, fMin + newSpan)];
      if (nHi > fMax) [nLo, nHi] = [Math.max(fMin, fMax - newSpan), fMax];
      setView({ zoom: [nLo, nHi] });
    };
    const dbl = () => setView({ zoom: null });
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerleave", leave);
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointerup", up);
    el.addEventListener("wheel", wheel, { passive: false });
    el.addEventListener("dblclick", dbl);
    return () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerleave", leave);
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("dblclick", dbl);
    };
  }, []);

  useEffect(() => {
    if (!expanded) return;
    const k = (ev: KeyboardEvent) => ev.key === "Escape" && setExpanded(false);
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, [expanded]);

  const status = frozen ? "FIGÉ" : !fresh && live ? "PLUS DE DONNÉES" : null;

  return (
    <Panel
      code="02"
      title="SPECTRE"
      className={"spectrum " + (expanded ? "expanded" : "")}
      right={
        <>
          {status && <span className="tag warn">{status}</span>}
          <BandChips />
          <FullSpectrumButton />
          <span className="tool-sep" />
          <Btn on={showPeak} pressed={showPeak} onClick={() => setView({ showPeak: !showPeak })} title="Enveloppe max-hold">
            MAX
          </Btn>
          {showPeak && (
            <Btn kind="ghost" onClick={resetPeak} title="Réinitialiser le max-hold">
              ↺
            </Btn>
          )}
          <Btn on={delta} pressed={delta} onClick={() => setView({ delta: !delta })} title="Excès par rapport à la référence">
            ΔRÉF
          </Btn>
          <Btn on={frozen} pressed={frozen} onClick={() => setView({ frozen: !frozen })} title="Figer spectre et chute d'eau">
            FIGER
          </Btn>
          <RelearnButton />
          {zoom && (
            <Btn kind="accent" onClick={() => setView({ zoom: null })} title="Revenir à la vue complète (double-clic)">
              1:1
            </Btn>
          )}
          <Btn
            on={expanded}
            pressed={expanded}
            onClick={() => setExpanded(!expanded)}
            title={expanded ? "Réduire (Échap)" : "Plein écran"}
          >
            {expanded ? "⤡" : "⤢"}
          </Btn>
        </>
      }
    >
      {chanMsg && <div className={"chan-msg " + chanKind}>{chanMsg}</div>}
      {baseline && (
        <div className="baseline">
          <span>RÉFÉRENCE EN COURS — garder le secteur sans drone</span>
          <div className="bar">
            <i style={{ width: pct + "%" }} />
          </div>
          <span>{pct} %</span>
        </div>
      )}
      <div className="spec-stack" ref={stack}>
        <div className="cv-slot">
          <SpectrumCanvas />
        </div>
        <div className="cv-slot">
          <WaterfallCanvas />
        </div>
      </div>
      <Hud spec={spec} />
      <RoiBar />
      <Contacts spec={spec} />
    </Panel>
  );
}
