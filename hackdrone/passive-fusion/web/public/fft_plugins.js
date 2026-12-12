"use strict";
// Extensible FFT decoder & data-exfiltration plugin registry (window.PF_FFT).
// Zero external dependencies, 100% offline. Future live decoders (DroneID, MAVLink,
// Wi-Fi, FHSS/ELRS, IQ demod) and exfiltration sinks register via PF_FFT.registerDecoder /
// PF_FFT.registerSink / PF_FFT.subscribe.

(function () {
  const MAX_CAPTURE_FRAMES = 600;
  const MAX_HOP_LOG = 24;

  const isNum = (v) => typeof v === "number" && isFinite(v);
  const dbToLin = (db) => Math.pow(10, db / 10);
  const linToDb = (x) => (x > 1e-30 ? 10 * Math.log10(x) : -300);

  function fmtNum(v, digits) {
    if (!isNum(v)) return "—";
    return v.toLocaleString("fr-FR", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function sliceRoi(ctx) {
    const f = ctx.f_hz || [];
    const p = ctx.p_dbm || [];
    const ref = ctx.ref_dbm || null;
    const peak = ctx.peak_dbm || null;
    const roi = ctx.roi;
    const lo = roi && isNum(roi.f_lo_hz) ? roi.f_lo_hz : -Infinity;
    const hi = roi && isNum(roi.f_hi_hz) ? roi.f_hi_hz : Infinity;
    const outF = [], outP = [], outRef = [], outPeak = [];
    for (let i = 0; i < f.length; i++) {
      const fv = f[i];
      if (!isNum(fv) || fv < lo || fv > hi) continue;
      const pv = p[i];
      if (!isNum(pv)) continue;
      outF.push(fv);
      outP.push(pv);
      outRef.push(ref && isNum(ref[i]) ? ref[i] : null);
      outPeak.push(peak && isNum(peak[i]) ? peak[i] : null);
    }
    return { f: outF, p: outP, ref: outRef, peak: outPeak };
  }

  function computeMetrics(ctx) {
    const sl = sliceRoi(ctx);
    const n = sl.f.length;
    if (n === 0) return null;

    const fLo = sl.f[0], fHi = sl.f[n - 1];
    const binHz = isNum(ctx.bin_hz) && ctx.bin_hz > 0
      ? ctx.bin_hz
      : (n > 1 ? Math.max(1, (fHi - fLo) / (n - 1)) : 200e3);
    const rbwHz = isNum(ctx.rbw_hz) && ctx.rbw_hz > 0 ? ctx.rbw_hz : binHz;

    let maxP = -Infinity, peakIdx = 0;
    let linSum = 0, logSum = 0;
    let excessMax = -Infinity;
    const sortedP = sl.p.slice().sort((a, b) => a - b);
    const noiseFloor = sortedP[Math.floor(n * 0.2)];

    for (let i = 0; i < n; i++) {
      const pv = sl.p[i];
      if (pv > maxP) { maxP = pv; peakIdx = i; }
      const lin = dbToLin(pv);
      linSum += lin;
      logSum += Math.log(Math.max(lin, 1e-30));
      const base = sl.ref[i] !== null ? sl.ref[i] : noiseFloor;
      if (pv - base > excessMax) excessMax = pv - base;
    }

    const meanLin = linSum / n;
    const meanDb = linToDb(meanLin);
    const geomLin = Math.exp(logSum / n);
    const flatness = meanLin > 0 ? Math.min(1, Math.max(0, geomLin / meanLin)) : 0;
    const crestDb = maxP - meanDb;
    const snrDb = maxP - noiseFloor;
    // Integrated channel power in dBm (accounting for bin spacing vs RBW).
    const pIntDbm = linToDb(linSum * (binHz / rbwHz));

    // Occupied bandwidth (99% of excess linear power above noise floor).
    const noiseLin = dbToLin(noiseFloor);
    let excTotal = 0;
    const excLin = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      const e = Math.max(0, dbToLin(sl.p[i]) - noiseLin);
      excLin[i] = e;
      excTotal += e;
    }
    let obwHz = 0;
    if (excTotal > 0) {
      let acc = 0, iLo = 0, iHi = n - 1;
      for (let i = 0; i < n; i++) {
        acc += excLin[i];
        if (acc >= 0.005 * excTotal) { iLo = i; break; }
      }
      acc = 0;
      for (let i = n - 1; i >= 0; i--) {
        acc += excLin[i];
        if (acc >= 0.005 * excTotal) { iHi = i; break; }
      }
      obwHz = Math.max(binHz, (sl.f[iHi] - sl.f[iLo]) + binHz);
    }

    // Heuristic modulation / signal signature hint.
    let signature = "Bruit de fond";
    if (excessMax >= 4.0 || snrDb >= 6.0) {
      if (obwHz < 1.5e6 && crestDb >= 8.0) signature = "Porteuse étroite / Balise CW";
      else if (obwHz >= 8e6 && flatness >= 0.35) signature = "Large bande / OFDM (Vidéo / OcuSync)";
      else if (obwHz >= 2e6 && crestDb < 10.0) signature = "Modulation numérique / Liaison drone";
      else signature = "Salves / Contrôle RC ou FHSS";
    }

    return {
      nBins: n,
      fLoHz: fLo,
      fHiHz: fHi,
      fCenterHz: 0.5 * (fLo + fHi),
      bwHz: Math.max(binHz, (fHi - fLo) + binHz),
      peakFreqHz: sl.f[peakIdx],
      peakDbm: maxP,
      noiseFloorDbm: noiseFloor,
      pIntDbm: pIntDbm,
      snrDb: snrDb,
      excessMaxDb: excessMax,
      obwHz: obwHz,
      flatness: flatness,
      crestDb: crestDb,
      signature: signature,
    };
  }

  // --------------------------------------------------- registry & capture ---
  const decoders = new Map();
  const sinks = new Map();
  const listeners = new Set();
  let activeDecoderId = "roi-metrics";
  let lastCtx = null;

  const capture = {
    active: false,
    startedAt: null,
    frames: [],
  };

  function registerDecoder(plugin) {
    if (!plugin || !plugin.id || typeof plugin.onFrame !== "function") {
      throw new Error("PF_FFT.registerDecoder requires { id, name, onFrame(ctx, metrics) }");
    }
    decoders.set(plugin.id, plugin);
    return plugin;
  }

  function registerSink(sink) {
    if (!sink || !sink.id || typeof sink.onFrame !== "function") {
      throw new Error("PF_FFT.registerSink requires { id, name, onFrame(frame) }");
    }
    sinks.set(sink.id, sink);
    return sink;
  }

  function subscribe(fn) {
    if (typeof fn === "function") listeners.add(fn);
    return () => listeners.delete(fn);
  }

  function listDecoders() {
    return Array.from(decoders.values()).map((d) => ({
      id: d.id,
      name: d.name || d.id,
      description: d.description || "",
    }));
  }

  function listSinks() {
    return Array.from(sinks.values()).map((s) => ({ id: s.id, name: s.name || s.id }));
  }

  function setActiveDecoder(id) {
    if (decoders.has(id)) {
      activeDecoderId = id;
      const d = decoders.get(id);
      if (typeof d.reset === "function") d.reset();
    }
    return activeDecoderId;
  }

  function getActiveDecoder() {
    return activeDecoderId;
  }

  function startCapture() {
    capture.active = true;
    capture.startedAt = Date.now() / 1000;
    capture.frames = [];
  }

  function stopCapture() {
    capture.active = false;
  }

  function clearCapture() {
    capture.frames = [];
    capture.startedAt = null;
  }

  function captureState() {
    return {
      active: capture.active,
      count: capture.frames.length,
      max: MAX_CAPTURE_FRAMES,
      startedAt: capture.startedAt,
    };
  }

  function processFrame(ctx) {
    lastCtx = ctx;
    const metrics = computeMetrics(ctx);

    if (capture.active) {
      const sl = sliceRoi(ctx);
      const rec = {
        t: ctx.t,
        backend: ctx.backend || null,
        calibrated: ctx.calibrated !== false,
        bin_hz: ctx.bin_hz || null,
        rbw_hz: ctx.rbw_hz || null,
        roi: ctx.roi ? { f_lo_hz: ctx.roi.f_lo_hz, f_hi_hz: ctx.roi.f_hi_hz } : null,
        metrics: metrics,
        f_hz: sl.f,
        p_dbm: sl.p,
        ref_dbm: sl.ref,
      };
      capture.frames.push(rec);
      if (capture.frames.length > MAX_CAPTURE_FRAMES) capture.frames.shift();
      for (const sink of sinks.values()) {
        try { sink.onFrame(rec); } catch (e) { console.error("PF_FFT sink error:", e); }
      }
    }

    for (const fn of listeners) {
      try { fn(ctx, metrics); } catch (e) { console.error("PF_FFT listener error:", e); }
    }

    const dec = decoders.get(activeDecoderId);
    let output = null;
    if (dec) {
      try {
        output = dec.onFrame(ctx, metrics);
      } catch (e) {
        output = { summary: "Erreur décodeur : " + e.message, lines: [] };
      }
    }
    return { metrics, output };
  }

  function triggerDownload(filename, text, mime) {
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function exportJson() {
    const payload = capture.frames.length
      ? {
          kind: "pf_fft_capture",
          exported_at: new Date().toISOString(),
          frame_count: capture.frames.length,
          frames: capture.frames,
        }
      : {
          kind: "pf_fft_snapshot",
          exported_at: new Date().toISOString(),
          frame: lastCtx ? { ...sliceRoi(lastCtx), t: lastCtx.t, roi: lastCtx.roi || null, metrics: computeMetrics(lastCtx) } : null,
        };
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    triggerDownload("pf-fft-" + stamp + ".json", JSON.stringify(payload, null, 2), "application/json");
    return capture.frames.length || (lastCtx ? 1 : 0);
  }

  function exportCsv() {
    const rows = [["frame_t", "f_hz", "f_mhz", "p_dbm", "ref_dbm", "excess_db"]];
    const sourceFrames = capture.frames.length
      ? capture.frames
      : (lastCtx ? [{ t: lastCtx.t, ...sliceRoi(lastCtx) }] : []);
    for (const fr of sourceFrames) {
      const f = fr.f_hz || fr.f || [];
      const p = fr.p_dbm || fr.p || [];
      const ref = fr.ref_dbm || fr.ref || [];
      for (let i = 0; i < f.length; i++) {
        const pv = p[i];
        const rv = ref[i];
        const ex = isNum(pv) && isNum(rv) ? (pv - rv).toFixed(2) : "";
        rows.push([
          isNum(fr.t) ? fr.t.toFixed(3) : "",
          Math.round(f[i]),
          (f[i] / 1e6).toFixed(4),
          isNum(pv) ? pv.toFixed(2) : "",
          isNum(rv) ? rv.toFixed(2) : "",
          ex,
        ]);
      }
    }
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const csvText = rows.map((r) => r.join(",")).join("\n") + "\n";
    triggerDownload("pf-fft-" + stamp + ".csv", csvText, "text/csv;charset=utf-8");
    return sourceFrames.length;
  }

  // ------------------------------------------- built-in starter decoders ---
  registerDecoder({
    id: "roi-metrics",
    name: "Analyse spectrale ROI",
    description: "Puissance intégrée, SNR, OBW 99 %, planéité spectrale et signature",
    onFrame(ctx, m) {
      if (!m) return { summary: "En attente de données FFT…", lines: [] };
      const lines = [
        "Signature estimée : " + m.signature,
        "Pic : " + fmtNum(m.peakFreqHz / 1e6, 3) + " MHz à " + fmtNum(m.peakDbm, 1) + " dBm (SNR " + fmtNum(m.snrDb, 1) + " dB)",
        "Puissance canal : " + fmtNum(m.pIntDbm, 1) + " dBm · OBW 99% : " + fmtNum(m.obwHz / 1e6, 2) + " MHz",
        "Plancher : " + fmtNum(m.noiseFloorDbm, 1) + " dBm · Planéité : " + fmtNum(m.flatness, 2) + " · Crête : " + fmtNum(m.crestDb, 1) + " dB",
      ];
      return { summary: m.signature + " · OBW " + fmtNum(m.obwHz / 1e6, 2) + " MHz", lines };
    },
  });

  // FHSS / Bursty hop tracker
  const hopState = { hops: [], lastPeakHz: null };
  registerDecoder({
    id: "burst-fhss",
    name: "Suivi salves / FHSS",
    description: "Journal des sauts de fréquence et salves détectées dans le canal borné",
    reset() {
      hopState.hops = [];
      hopState.lastPeakHz = null;
    },
    onFrame(ctx, m) {
      if (!m) return { summary: "En attente de spectre…", lines: [] };
      const hot = m.excessMaxDb >= 5.0 || m.snrDb >= 8.0;
      if (hot && (hopState.lastPeakHz === null || Math.abs(m.peakFreqHz - hopState.lastPeakHz) >= 500e3)) {
        hopState.lastPeakHz = m.peakFreqHz;
        hopState.hops.unshift({
          t: ctx.t,
          fMhz: m.peakFreqHz / 1e6,
          pDbm: m.peakDbm,
          exDb: m.excessMaxDb,
        });
        if (hopState.hops.length > MAX_HOP_LOG) hopState.hops.pop();
      }
      const recent = hopState.hops.filter((h) => isNum(ctx.t) && isNum(h.t) && ctx.t - h.t <= 10);
      const rate = recent.length / 10;
      const lines = [
        "Sauts / pics détectés (10 s) : " + recent.length + " (" + fmtNum(rate, 1) + " /s) · journal : " + hopState.hops.length,
      ];
      for (const h of hopState.hops.slice(0, 5)) {
        const dt = isNum(ctx.t) && isNum(h.t) ? "−" + fmtNum(Math.max(0, ctx.t - h.t), 1) + " s" : "";
        lines.push("• " + fmtNum(h.fMhz, 3) + " MHz · " + fmtNum(h.pDbm, 1) + " dBm (+" + fmtNum(h.exDb, 1) + " dB) " + dt);
      }
      return {
        summary: recent.length ? recent.length + " saut(s) / 10 s" : "Aucune salve active dans le canal",
        lines,
      };
    },
  });

  // Raw tap / External live decoding & exfiltration hook
  registerDecoder({
    id: "raw-tap",
    name: "Flux brut / Décodage externe",
    description: "Prépare le canal ROI pour un décodeur live (DroneID, MAVLink, Wi-Fi) ou exfiltration",
    onFrame(ctx, m) {
      if (!m) return { summary: "Aucun flux actif", lines: [] };
      const binKhz = isNum(ctx.bin_hz) ? fmtNum(ctx.bin_hz / 1e3, 0) + " kHz" : "—";
      const rbwKhz = isNum(ctx.rbw_hz) ? fmtNum(ctx.rbw_hz / 1e3, 0) + " kHz" : "—";
      const sw = isNum(ctx.sweep_hz) ? fmtNum(ctx.sweep_hz, 1) + " Hz" : "—";
      const lines = [
        "Cible ROI : Fc " + fmtNum(m.fCenterHz / 1e6, 3) + " MHz · BW " + fmtNum(m.bwHz / 1e6, 2) + " MHz (" + m.nBins + " bins)",
        "Résolution : bin " + binKhz + " · RBW " + rbwKhz + " · cadence " + sw,
        "API flux live : WebSocket /ws/fft · GET /api/fft/snapshot?format=json|csv · POST /api/fft/roi",
        "Hook JS : window.PF_FFT.registerDecoder({ id, name, onFrame }) / .subscribe(fn)",
      ];
      return { summary: "Prêt pour démodulation (" + m.nBins + " bins @ " + binKhz + ")", lines };
    },
  });

  window.PF_FFT = {
    registerDecoder,
    registerSink,
    subscribe,
    listDecoders,
    listSinks,
    setActiveDecoder,
    getActiveDecoder,
    processFrame,
    computeMetrics,
    startCapture,
    stopCapture,
    clearCapture,
    captureState,
    exportJson,
    exportCsv,
    getLastContext: () => lastCtx,
  };
})();
