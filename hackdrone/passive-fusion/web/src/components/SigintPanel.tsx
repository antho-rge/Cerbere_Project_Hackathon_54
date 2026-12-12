import { useEffect, useState } from "react";
import { boundsExtent, postChannel, toggleFullSpectrum, useChanUi } from "../lib/channel";
import { buf, reprocess, resetPeak, WF_CAL_RANGE } from "../lib/fftbuf";
import { fmt, isNum, storeSet } from "../lib/format";
import { postJson } from "../lib/live";
import { pfFft, setView, useFeed, useView } from "../lib/store";
import { WF_PALETTES } from "../lib/theme";
import { Section } from "./Drawer";
import { Btn } from "./Panel";

function ChannelSection() {
  const ch = useFeed((s) => s.last?.channel ?? null);
  const { busy, msg, kind } = useChanUi();
  const [lo, setLo] = useState("");
  const [hi, setHi] = useState("");
  const [bMin, bMax] = boundsExtent(ch);
  const listenKey = JSON.stringify(ch?.listen_hz ?? null);

  // follow the active selection until the operator types
  useEffect(() => {
    const l = ch?.listen_hz;
    const one = l && l.length === 1 ? l[0] : null;
    setLo(String(Math.round(((one ? one[0] : bMin) / 1e6) * 10) / 10));
    setHi(String(Math.round(((one ? one[1] : bMax) / 1e6) * 10) / 10));
  }, [listenKey, bMin, bMax]);

  const groups = new Map<string, NonNullable<typeof ch>["channels"]>();
  for (const c of ch?.channels ?? []) {
    const g = c.group || c.band;
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g)!.push(c);
  }
  const boundsTxt = (ch?.bounds_hz ?? []).map(([a, z]) => `${Math.round(a / 1e6)}–${Math.round(z / 1e6)}`).join(" · ");

  return (
    <Section title="CANAL ÉCOUTÉ">
      <div className="row">
        <span className={"tag " + (ch?.control_connected ? "ok" : "")}>
          {ch?.control_connected ? "CONTRÔLE RÉCEPTEUR" : "VUE LOCALE"}
        </span>
        <span className="dim">bornes {boundsTxt || "—"} MHz</span>
      </div>
      <div className="row">
        <Btn
          on={Boolean(ch?.full_spectrum)}
          pressed={Boolean(ch?.full_spectrum)}
          kind={ch?.full_spectrum ? "accent" : undefined}
          disabled={busy || !(ch?.full_spectrum_supported && ch?.control_connected)}
          title={
            ch?.full_spectrum_supported && ch?.control_connected
              ? "Basculer entre les bandes drone et tout le spectre du récepteur"
              : "Disponible uniquement avec un récepteur réel connecté (RSA306B ou HackRF)"
          }
          onClick={async () => {
            if (await toggleFullSpectrum(!ch?.full_spectrum)) resetPeak();
          }}
        >
          {ch?.full_spectrum ? "PLEIN SPECTRE ACTIF — REVENIR AUX BANDES DRONE" : "SCANNER TOUT LE SPECTRE DISPO"}
        </Btn>
      </div>
      <label className="field">
        <span>Canal courant</span>
        <select
          value={ch?.channel_id ?? ""}
          disabled={busy}
          onChange={(e) => e.target.value && postChannel({ channel_id: e.target.value })}
        >
          <option value="">—</option>
          {[...groups.entries()].map(([g, items]) => (
            <optgroup key={g} label={g}>
              {items.map((c) => (
                <option key={c.id} value={c.id} disabled={c.available === false}>
                  {c.label}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      <form
        className="row range-form"
        onSubmit={(e) => {
          e.preventDefault();
          const a = parseFloat(lo), b = parseFloat(hi);
          if (isNum(a) && isNum(b)) postChannel({ lo_mhz: a, hi_mhz: b });
        }}
      >
        <label className="field small">
          <span>De (MHz)</span>
          <input type="number" step="0.5" value={lo} onChange={(e) => setLo(e.target.value)} />
        </label>
        <label className="field small">
          <span>À (MHz)</span>
          <input type="number" step="0.5" value={hi} onChange={(e) => setHi(e.target.value)} />
        </label>
        <Btn type="submit" kind="accent" disabled={busy}>
          BORNER
        </Btn>
      </form>
      {msg && <div className={"msg " + kind}>{msg}</div>}
    </Section>
  );
}

function DisplaySection() {
  const { palette, wfLo, wfHi, wfCustom } = useView();
  const setRange = (lo: number, hi: number) => {
    if (!isNum(lo) || !isNum(hi) || hi <= lo) return;
    setView({ wfLo: lo, wfHi: hi, wfCustom: true });
  };
  const auto = () => {
    // fit the colour scale on the newest row: 5th percentile .. max + 3 dB
    const row = buf.wfRows[buf.wfRows.length - 1];
    if (!row) {
      setView({ wfLo: WF_CAL_RANGE[0], wfHi: WF_CAL_RANGE[1], wfCustom: false });
      return;
    }
    const v = Array.from(row.p).filter(Number.isFinite).sort((a, b) => a - b);
    if (!v.length) return;
    const lo = Math.floor(v[Math.floor(v.length * 0.05)] / 5) * 5 - 5;
    const hi = Math.ceil((v[v.length - 1] + 3) / 5) * 5;
    setView({ wfLo: lo, wfHi: Math.max(hi, lo + 20), wfCustom: true });
  };
  const stops = (WF_PALETTES[palette] ?? WF_PALETTES.phosphor).stops;
  return (
    <Section title="CHUTE D'EAU">
      <div className="row">
        <label className="field">
          <span>Palette</span>
          <select
            value={palette}
            onChange={(e) => {
              setView({ palette: e.target.value });
              storeSet("pf.palette", e.target.value);
            }}
          >
            {Object.entries(WF_PALETTES).map(([id, p]) => (
              <option key={id} value={id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field small">
          <span>Min</span>
          <input type="number" step="5" value={wfLo} onChange={(e) => setRange(parseFloat(e.target.value), wfHi)} />
        </label>
        <label className="field small">
          <span>Max</span>
          <input type="number" step="5" value={wfHi} onChange={(e) => setRange(wfLo, parseFloat(e.target.value))} />
        </label>
        <Btn on={wfCustom} onClick={auto} title="Caler l'échelle sur le dernier spectre">
          AUTO
        </Btn>
      </div>
      <div className="ramp">
        <span>{String(wfLo).replace("-", "−")}</span>
        <i style={{ background: `linear-gradient(90deg, ${stops.join(", ")})` }} />
        <span>
          {String(wfHi).replace("-", "−")} {buf.calibrated ? "dBm" : "dB rel."}
        </span>
      </div>
    </Section>
  );
}

function DecoderSection() {
  const res = useFeed((s) => s.decoderRes);
  const roi = useView((s) => s.roi);
  const api = pfFft();
  const [active, setActive] = useState(() => api?.getActiveDecoder() ?? "");
  const [, force] = useState(0);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);
  if (!api) return <Section title="DÉCODAGE">Registre PF_FFT absent (fft_plugins.js).</Section>;

  const m = res?.metrics;
  const out = res?.output;
  const cs = api.captureState();
  const exp = (fn: () => number, what: string) => {
    const n = fn();
    setMsg(n ? { text: `Export ${what} : ${n} trame${n > 1 ? "s" : ""}.`, err: false } : { text: "Aucune donnée FFT à exporter.", err: true });
  };
  const publish = async () => {
    const body = roi
      ? { f_lo_hz: roi.f_lo_hz, f_hi_hz: roi.f_hi_hz, decoder: api.getActiveDecoder(), armed: true }
      : { f_lo_hz: null, f_hi_hz: null, armed: false };
    try {
      const r = await postJson("/api/fft/roi", body);
      setMsg(
        r.ok
          ? { text: r.json.roi ? "ROI publiée sur /api/fft/roi et /ws/fft." : "ROI effacée sur le serveur.", err: false }
          : { text: r.json?.error || "Échec de publication ROI.", err: true },
      );
    } catch {
      setMsg({ text: "Serveur injoignable.", err: true });
    }
  };

  return (
    <>
      <Section title={roi ? `ANALYSE ROI ${fmt((roi.f_lo_hz + roi.f_hi_hz) / 2e6, 1)} MHz` : "ANALYSE (tout le spectre — glisser pour une ROI)"}>
        <label className="field">
          <span>Décodeur</span>
          <select
            value={active}
            onChange={(e) => {
              api.setActiveDecoder(e.target.value);
              setActive(api.getActiveDecoder());
              reprocess();
            }}
          >
            {api.listDecoders().map((d) => (
              <option key={d.id} value={d.id} title={d.description}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        {m ? (
          <div className="metrics">
            <Metric k="Fc" v={fmt(m.fCenterHz / 1e6, 2) + " MHz"} />
            <Metric k="BW" v={fmt(m.bwHz / 1e6, 2) + " MHz"} />
            <Metric k="OBW 99 %" v={fmt(m.obwHz / 1e6, 2) + " MHz"} />
            <Metric k="P int." v={fmt(m.pIntDbm, 1) + " dBm"} />
            <Metric k="SNR" v={fmt(m.snrDb, 1) + " dB"} />
            <Metric k="Crête" v={fmt(m.crestDb, 1) + " dB"} />
            <Metric k="Signature" v={m.signature} wide />
          </div>
        ) : (
          <div className="dim">En attente de spectre…</div>
        )}
        {out?.summary && <div className="dec-summary">{out.summary}</div>}
        {out?.lines?.length ? <pre className="dec-out">{out.lines.join("\n")}</pre> : null}
      </Section>

      <Section title="CAPTURE & EXPORT">
        <div className="row">
          <Btn
            kind={cs.active ? "danger" : "accent"}
            pressed={cs.active}
            onClick={() => {
              if (cs.active) api.stopCapture();
              else api.startCapture();
              force((n) => n + 1);
            }}
          >
            {cs.active ? "■ STOP" : "● CAPTURER"}
          </Btn>
          <span className="dim">
            {cs.count} / {cs.max} trames
          </span>
        </div>
        <div className="row">
          <Btn onClick={() => exp(api.exportJson, "JSON")}>JSON</Btn>
          <Btn onClick={() => exp(api.exportCsv, "CSV")}>CSV</Btn>
          <Btn onClick={publish} title="Publier la ROI pour les décodeurs externes">
            PUBLIER ROI
          </Btn>
        </div>
        {msg && <div className={"msg " + (msg.err ? "err" : "ok")}>{msg.text}</div>}
        <p className="hint">
          Flux externes : <code>WS /ws/fft</code> · <code>GET /api/fft/snapshot</code> · <code>POST /api/fft/roi</code>
        </p>
      </Section>
    </>
  );
}

function Metric({ k, v, wide }: { k: string; v: string; wide?: boolean }) {
  return (
    <div className={"metric " + (wide ? "wide" : "")}>
      <span>{k}</span>
      <b>{v}</b>
    </div>
  );
}

export function SigintPanel() {
  return (
    <>
      <ChannelSection />
      <DecoderSection />
      <DisplaySection />
    </>
  );
}
