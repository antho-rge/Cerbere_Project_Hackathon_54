"use strict";
// Dashboard for pf-fusion: WebSocket client + canvas drawing. No dependency, no external resource.

(function () {
  const WINDOW_S = 120;
  const R_MIN = 1, R_MAX = 1000;
  const SILENT_S = 2;          // a source silent for longer is shown grey
  const STALE_LINK_S = 5;      // no WS message for longer: connection considered lost
  const TRUTH_FRESH_S = 2;

  const VERDICTS = {
    none: "RAS",
    passive: "DRONE DÉTECTÉ — écoute passive",
    confirmed: "DRONE CONFIRMÉ — passif + radar",
    radar_only: "Cible mobile radar, non confirmée",
  };
  const KINDS = { continuous: "émission continue", bursty: "émission par salves" };
  const BACKENDS = { rsa: "RSA306B", hackrf: "HackRF (repli)", sim: "simulateur", replay: "rejeu" };

  const $ = (id) => document.getElementById(id);
  const isNum = (v) => typeof v === "number" && isFinite(v);
  const get = (o, k) => (o && typeof o === "object" && k in o ? o[k] : null);

  function fmt(v, digits) {
    if (!isNum(v)) return "—";
    return v.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function fmtRange(v) {
    if (!isNum(v)) return "—";
    return fmt(v, v < 10 ? 1 : 0);
  }
  function fmtMHz(hz) { return isNum(hz) ? fmt(hz / 1e6, 1) + " MHz" : "—"; }

  let history = [];          // light points {t, range_m, range_sigma_m, passive_range_m, radar_range_m, truth_range_m, verdict}
  let last = null;           // last full message {state, spectrum, truth, server}
  let lastRx = 0;            // performance.now() of last WS message
  let models = null;         // /api/calibration (L10), optional
  let ws = null;
  let retryMs = 500;

  // ---------------------------------------------------------------- data ---
  function lightFrom(msg) {
    const st = get(msg, "state");
    if (!st) return null;
    const serverT = get(get(msg, "server"), "t");
    const t = isNum(get(st, "t")) ? st.t : serverT;
    if (!isNum(t)) return null;
    let truthR = null;
    const tr = get(msg, "truth");
    if (tr && get(tr, "present") !== false && isNum(get(tr, "range_m")) && isNum(get(tr, "t_rx")) && isNum(serverT)
        && serverT - tr.t_rx <= TRUTH_FRESH_S) truthR = tr.range_m;
    return {
      t: t,
      range_m: get(st, "range_m"),
      range_sigma_m: get(st, "range_sigma_m"),
      passive_range_m: get(st, "passive_range_m"),
      radar_range_m: get(st, "radar_range_m"),
      truth_range_m: truthR,
      verdict: get(st, "verdict"),
    };
  }

  function trimHistory() {
    if (!history.length) return;
    const tEnd = history[history.length - 1].t;
    let i = 0;
    while (i < history.length && history[i].t < tEnd - WINDOW_S) i++;
    if (i) history = history.slice(i);
  }

  function onMessage(msg) {
    lastRx = performance.now();
    if (get(msg, "type") === "history") {
      const items = get(msg, "items");
      history = Array.isArray(items) ? items.filter((h) => h && isNum(h.t)) : [];
      trimHistory();
      return;
    }
    last = msg;
    try { alertOnVerdict(get(get(msg, "state"), "verdict")); } catch (e) { console.error(e); }
    try { wfIngest(get(msg, "spectrum")); } catch (e) { console.error(e); }
    const p = lightFrom(msg);
    if (p && (!history.length || p.t > history[history.length - 1].t)) {
      history.push(p);
      trimHistory();
    }
    render();
  }

  // ----------------------------------------------------------- websocket ---
  function connect() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    try {
      ws = new WebSocket(proto + "//" + location.host + "/ws");
    } catch (e) {
      scheduleReconnect();
      return;
    }
    ws.onopen = () => { retryMs = 500; };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      try { onMessage(msg); } catch (e) { console.error(e); }
    };
    ws.onclose = () => { ws = null; scheduleReconnect(); };
    ws.onerror = () => { try { ws && ws.close(); } catch (e) { /* ignore */ } };
  }
  function scheduleReconnect() {
    setTimeout(connect, retryMs);
    retryMs = Math.min(retryMs * 2, 5000);
  }

  // --------------------------------------------------------------- panels ---
  function setClass(el, base, cls) { el.className = base + " " + cls; }

  function renderBanner(st, linkOk) {
    const banner = $("banner");
    if (!linkOk) {
      setClass(banner, "banner", "v-unknown");
      $("verdict").textContent = "Connexion au serveur perdue…";
    } else {
      const v = get(st, "verdict");
      setClass(banner, "banner", v in VERDICTS ? "v-" + v : "v-unknown");
      $("verdict").textContent = VERDICTS[v] || "État inconnu";
    }
    const health = get(st, "health");
    for (const [src, id] of [["rsa", "pill-rsa"], ["radar", "pill-radar"]]) {
      const age = get(get(health, src), "age_s");
      const on = linkOk && isNum(age) && age <= SILENT_S;
      setClass($(id), "pill", on ? "on" : "off");
    }
  }

  function renderRange(st) {
    const r = get(st, "range_m"), s = get(st, "range_sigma_m");
    // The banner follows `verdict` (§7.12 rule 2). While a track is ending (status coasting/tracking
    // but verdict "none") the range is only a leftover: shown small, grey and labelled as such, so a
    // green "RAS" never sits next to a big live-looking distance.
    const stale = get(st, "verdict") === "none" && isNum(r);
    const rangeEl = $("range");
    setClass(rangeEl, "range", stale ? "stale" : "");
    if (stale) rangeEl.textContent = "dernière estimation : " + fmtRange(r) + " m";
    else {
      rangeEl.textContent = isNum(r) ? fmtRange(r) + " m" : "— m";
      if (isNum(r) && isNum(s)) {   // smaller, on its own line if needed: the box is narrow on a laptop
        const sig = document.createElement("span");
        sig.className = "range-sigma";
        sig.textContent = "± " + fmtRange(s) + " m";
        rangeEl.appendChild(document.createTextNode(" "));
        rangeEl.appendChild(sig);
      }
    }
    const motion = $("motion");
    const ap = get(st, "approaching"), v = get(st, "v_radial_mps"), eta = get(st, "eta_s");
    if (stale) {
      motion.textContent = "";
      setClass(motion, "motion", "");
    } else if (ap === true) {
      let txt = "en approche" + (isNum(v) ? " à " + fmt(Math.abs(v), 1) + " m/s" : "");
      if (isNum(eta)) txt += " — arrivée dans " + fmt(eta, 0) + " s";
      motion.textContent = txt;
      setClass(motion, "motion", "approach");
    } else if (ap === false) {
      motion.textContent = "s'éloigne" + (isNum(v) ? " à " + fmt(Math.abs(v), 1) + " m/s" : "");
      setClass(motion, "motion", "away");
    } else {
      motion.textContent = "";
      setClass(motion, "motion", "");
    }
    $("coast").classList.toggle("hidden", stale || get(st, "status") !== "coasting");
    const parts = [];
    const f = get(st, "f_center_hz"), bw = get(st, "bw_hz"), p = get(st, "p_dbm");
    if (isNum(f)) parts.push(fmtMHz(f) + (isNum(bw) ? " · " + fmtMHz(bw) : ""));
    if (isNum(p)) parts.push(fmt(p, 1) + " dBm");
    const pr = get(st, "passive_range_m"), rr = get(st, "radar_range_m");
    if (isNum(pr)) parts.push("passif " + fmtRange(pr) + " m" +
      (isNum(get(st, "passive_range_sigma_m")) ? " ± " + fmtRange(st.passive_range_sigma_m) + " m" : ""));
    if (isNum(rr)) parts.push("radar " + fmtRange(rr) + " m");
    $("detail").textContent = parts.join("   ·   ");
  }

  function renderFooter(msg) {
    const st = get(msg, "state"), spec = get(msg, "spectrum"), srv = get(msg, "server");
    const off = get(st, "p0_offset_db"), offS = get(st, "p0_offset_sigma_db"), n = get(st, "p0_updates");
    $("foot-p0").textContent = "Décalage P0 appris : " + (isNum(off) ? (off >= 0 ? "+" : "") + fmt(off, 1) + " dB" : "—") +
      (isNum(offS) ? " ± " + fmt(offS, 1) + " dB" : "") + " · recalages : " + (isNum(n) ? n : "—");

    let mtxt = "Modèles : ";
    const bands = get(models, "bands") || models;
    if (bands && typeof bands === "object" && !Array.isArray(bands)) {
      const items = [];
      for (const key of Object.keys(bands)) {
        const m = get(bands[key], "model") || bands[key];
        const p0 = get(m, "p0_dbm"), nn = get(m, "n");
        if (!isNum(p0) && !isNum(nn)) continue;
        const src = get(m, "source") || get(bands[key], "source");
        items.push(key + " P0 " + fmt(p0, 1) + " dBm, n " + fmt(nn, 2) +
          " (" + (src === "default" ? "défaut" : src === "calibrated" ? "calibré" : src || "?") + ")");
      }
      mtxt += items.length ? items.join(" · ") : "—";
    } else {
      mtxt += "—";
    }
    $("foot-models").textContent = mtxt;

    const health = get(st, "health"), lines = [];
    for (const [src, name] of [["rsa", "Passif"], ["radar", "Radar"]]) {
      const h = get(health, src);
      if (!h) { lines.push(name + " : —"); continue; }
      const age = get(h, "age_s"), rate = get(h, "rate_hz"), skew = get(h, "clock_skew_s"), err = get(h, "errors");
      let txt = name + " : " + (isNum(rate) ? fmt(rate, 1) : "—") + " msg/s, âge " + (isNum(age) ? fmt(age, 1) + " s" : "—") +
        ", horloge " + (isNum(skew) ? (skew >= 0 ? "+" : "") + fmt(skew, 2) + " s" : "—") + ", erreurs " + (isNum(err) ? err : "—");
      if (isNum(skew) && Math.abs(skew) > 0.5) txt += " ⚠";
      lines.push(txt);
    }
    $("foot-sources").textContent = lines.join(" · ");

    const misc = [];
    const backend = get(spec, "backend");
    misc.push("Récepteur : " + (backend ? BACKENDS[backend] || backend : "—"));
    if (isNum(get(srv, "engine_errors")) && srv.engine_errors > 0) misc.push("erreurs moteur : " + srv.engine_errors);
    if (isNum(get(srv, "invalid_lines"))) misc.push("lignes invalides : " + srv.invalid_lines);
    const foot = $("foot-misc");
    foot.textContent = misc.join(" · ");
    if (get(spec, "overrange") === true) {
      const a = document.createElement("span");
      a.className = "alert";
      a.textContent = " · SATURATION du récepteur";
      foot.appendChild(a);
    }
  }

  // --------------------------------------------------------------- canvas ---
  function prepCanvas(c) {
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(c.clientWidth, 50), h = Math.max(c.clientHeight, 50);
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
    }
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx, w, h };
  }
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#ccc";

  function drawChart() {
    const { ctx, w, h } = prepCanvas($("chart"));
    const L = 56, R = 12, T = 10, B = 28;
    const pw = w - L - R, ph = h - T - B;
    if (pw < 10 || ph < 10) return;
    const tEnd = history.length ? history[history.length - 1].t : 0;
    const xOf = (t) => L + pw * (1 - (tEnd - t) / WINDOW_S);
    const lmin = Math.log10(R_MIN), lmax = Math.log10(R_MAX);
    const clampR = (r) => Math.min(Math.max(r, R_MIN), R_MAX);
    const yOf = (r) => T + ph * (1 - (Math.log10(clampR(r)) - lmin) / (lmax - lmin));

    ctx.font = "13px system-ui, sans-serif";
    ctx.strokeStyle = "#30363d";
    ctx.fillStyle = "#8b949e";
    ctx.lineWidth = 1;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const r of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]) {
      const y = yOf(r);
      ctx.globalAlpha = [1, 10, 100, 1000].includes(r) ? 1 : 0.45;
      ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(L + pw, y); ctx.stroke();
      ctx.globalAlpha = 1;
      if ([1, 3, 10, 30, 100, 300, 1000].includes(r) || r === 2 || r === 5 || r === 20 || r === 50 || r === 200 || r === 500)
        ctx.fillText(String(r), L - 6, y);
    }
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let s = 0; s <= WINDOW_S; s += 30) {
      const x = L + pw * (1 - s / WINDOW_S);
      ctx.beginPath(); ctx.moveTo(x, T); ctx.lineTo(x, T + ph); ctx.stroke();
      ctx.textAlign = s === 0 ? "right" : s === WINDOW_S ? "left" : "center";
      ctx.fillText(s === 0 ? "maintenant" : "−" + s + " s", x, T + ph + 6);
    }
    if (!history.length) return;

    ctx.save();
    ctx.beginPath(); ctx.rect(L, T, pw, ph); ctx.clip();

    // contiguous segments of the fused estimate
    const segs = [];
    let cur = [];
    for (const p of history) {
      if (isNum(p.range_m)) cur.push(p);
      else if (cur.length) { segs.push(cur); cur = []; }
    }
    if (cur.length) segs.push(cur);

    const fused = css("--c-fused");
    for (const seg of segs) {
      const withS = seg.filter((p) => isNum(p.range_sigma_m));
      if (withS.length > 1) {
        ctx.beginPath();
        withS.forEach((p, i) => { const x = xOf(p.t), y = yOf(p.range_m + p.range_sigma_m); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
        for (let i = withS.length - 1; i >= 0; i--) {
          const p = withS[i];
          ctx.lineTo(xOf(p.t), yOf(Math.max(p.range_m - p.range_sigma_m, R_MIN)));
        }
        ctx.closePath();
        ctx.fillStyle = "rgba(240, 246, 252, 0.16)";
        ctx.fill();
      }
      ctx.beginPath();
      seg.forEach((p, i) => { const x = xOf(p.t), y = yOf(p.range_m); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.strokeStyle = fused;
      ctx.lineWidth = 3;
      ctx.stroke();
      if (seg.length === 1) { ctx.fillStyle = fused; ctx.fillRect(xOf(seg[0].t) - 3, yOf(seg[0].range_m) - 3, 6, 6); }
    }

    // truth (dashed)
    ctx.setLineDash([8, 6]);
    ctx.strokeStyle = css("--c-truth");
    ctx.lineWidth = 2;
    let open = false;
    ctx.beginPath();
    for (const p of history) {
      if (isNum(p.truth_range_m)) {
        const x = xOf(p.t), y = yOf(p.truth_range_m);
        open ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        open = true;
      } else open = false;
    }
    ctx.stroke();
    ctx.setLineDash([]);

    // measurement points (deduplicated: only draw when value changes)
    function dots(key, color, radius) {
      ctx.fillStyle = color;
      let prev = null;
      for (const p of history) {
        const v = p[key];
        if (!isNum(v)) { prev = null; continue; }
        if (v === prev) continue;
        prev = v;
        ctx.beginPath(); ctx.arc(xOf(p.t), yOf(v), radius, 0, 2 * Math.PI); ctx.fill();
      }
    }
    dots("passive_range_m", css("--c-passive"), 3.5);
    dots("radar_range_m", css("--c-radar"), 4);
    ctx.restore();
  }

  // ------------------------------------------- frequency axis (B2, shared) ---
  // Piecewise-linear axis: each contiguous run of bins (2.4 GHz, 5.8 GHz, ...) gets a width
  // proportional to its span, separated by a fixed hatched gap, so that the bands are not
  // squeezed into a few pixels of a linear 2.4-5.9 GHz axis. Spectrum and waterfall share it.
  const PLOT_L = 56, PLOT_R = 12;
  const GAP_PX = 26;           // width of the "no measurement" strip between two bands
  const GAP_FACTOR = 4;        // a frequency step this many times the median step is a gap

  // Finite, ascending copies of f_hz / p_dbm / ref_dbm (null where not a number).
  function specArrays(spec) {
    const f = get(spec, "f_hz"), p = get(spec, "p_dbm"), ref = get(spec, "ref_dbm");
    if (!Array.isArray(f) || !Array.isArray(p)) return null;
    const idx = [];
    const n = Math.min(f.length, p.length);
    for (let i = 0; i < n; i++) if (isNum(f[i])) idx.push(i);
    if (idx.length < 2) return null;
    for (let k = 1; k < idx.length; k++) {
      if (f[idx[k]] < f[idx[k - 1]]) { idx.sort((a, b) => f[a] - f[b]); break; }
    }
    const pick = (arr) => idx.map((i) => (isNum(arr[i]) ? arr[i] : null));
    return { f: idx.map((i) => f[i]), p: pick(p), ref: Array.isArray(ref) ? pick(ref) : null };
  }

  function freqAxis(f, x0, width) {
    const n = f.length;
    const d = [];
    for (let i = 1; i < n; i++) if (f[i] > f[i - 1]) d.push(f[i] - f[i - 1]);
    d.sort((a, b) => a - b);
    const step = d.length ? d[d.length >> 1] : 1;
    const segs = [];
    let i0 = 0;
    for (let i = 1; i <= n; i++) {
      if (i === n || f[i] - f[i - 1] > GAP_FACTOR * step) {
        segs.push({ i0, i1: i - 1, fa: f[i0] - step / 2, fb: f[i - 1] + step / 2 });
        i0 = i;
      }
    }
    const nGap = segs.length - 1;
    const gapPx = nGap ? Math.min(GAP_PX, (width * 0.15) / nGap) : 0;
    const usable = width - gapPx * nGap;
    const span = segs.reduce((s, g) => s + (g.fb - g.fa), 0);
    let x = x0;
    for (const g of segs) {
      g.xa = x;
      g.xb = x + (usable * (g.fb - g.fa)) / span;
      x = g.xb + gapPx;
    }
    function xOf(hz) {
      if (hz <= segs[0].fa) return segs[0].xa;
      for (let k = 0; k < segs.length; k++) {
        const g = segs[k];
        if (hz > g.fb) continue;
        if (hz >= g.fa) return g.xa + ((g.xb - g.xa) * (hz - g.fa)) / (g.fb - g.fa);
        const q = segs[k - 1];   // hz lies in the gap between q and g (k > 0 here)
        return q.xb + ((g.xa - q.xb) * (hz - q.fb)) / (g.fa - q.fb);
      }
      return segs[segs.length - 1].xb;
    }
    const gaps = [];
    for (let k = 1; k < segs.length; k++) gaps.push([segs[k - 1].xb, segs[k].xa]);
    return { f, segs, gaps, step, x0, width, xOf };
  }

  function hatch(ctx, x, y, w, h) {
    ctx.save();
    ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip();
    ctx.fillStyle = "#21262d";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = "#444c56";
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let s = -h; s < w; s += 8) { ctx.moveTo(x + s, y + h); ctx.lineTo(x + s + h, y); }
    ctx.stroke();
    ctx.restore();
  }

  function niceStepMHz(pxPerMHz) {
    for (const s of [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000]) if (s * pxPerMHz >= 64) return s;
    return 1000;
  }

  function bandOf(spec) {
    const band = get(spec, "band_hz");
    if (!Array.isArray(band) || band.length !== 2 || !isNum(band[0]) || !isNum(band[1])) return null;
    return [Math.min(band[0], band[1]), Math.max(band[0], band[1])];
  }

  // ------------------------------------------- other emitters list (B6) ---
  // `emitters` (optional key of rsa_spectrum): every emitter followed by pf-detect, the contract
  // one flagged `primary`. Only the others are listed here, under the spectrum. Built with
  // textContent only (values come from the network).
  // Created here (not in index.html): looked up without $() and kept in `emBox`.
  let emBox = null;
  function emittersBox() {
    if (emBox && emBox.isConnected) return emBox;
    let box = null;
    const anchor = document.querySelector(".spectrum-box .spec-foot");
    if (!anchor) return null;
    box = document.createElement("div");
    box.id = "spec-emitters";
    box.className = "spec-emitters hidden";
    anchor.insertAdjacentElement("afterend", box);
    emBox = box;
    return box;
  }

  function drawEmitters(spec) {
    const box = emittersBox();
    if (!box) return;
    const list = get(spec, "emitters");
    const others = Array.isArray(list)
      ? list.filter((e) => e && typeof e === "object" && !get(e, "primary") && isNum(get(e, "f_center_hz"))).slice(0, 8)
      : [];
    box.replaceChildren();
    box.classList.toggle("hidden", others.length === 0);
    if (!others.length) return;
    const title = document.createElement("div");
    title.className = "spec-emitters-title";
    title.textContent = "Autres émetteurs (" + others.length + ")";
    box.appendChild(title);
    const ul = document.createElement("ul");
    for (const e of others) {
      const li = document.createElement("li");
      const kind = get(e, "kind"), age = get(e, "age_s");
      const parts = [
        fmtMHz(get(e, "f_center_hz")),
        "largeur " + fmtMHz(get(e, "bw_hz")),
        fmt(get(e, "p_dbm"), 1) + " dBm",
      ];
      if (isNum(get(e, "excess_db"))) parts.push("+" + fmt(get(e, "excess_db"), 1) + " dB");
      if (kind) parts.push(KINDS[kind] || String(kind));
      if (isNum(age)) parts.push("depuis " + fmt(age, 0) + " s");
      li.textContent = parts.join(" · ") + (get(e, "stale") ? " (perdu)" : "");
      if (get(e, "stale")) li.className = "stale";
      ul.appendChild(li);
    }
    box.appendChild(ul);
  }

  function drawSpectrum(spec, linkOk) {
    try { drawEmitters(spec); } catch (e) { console.error(e); }
    const { ctx, w, h } = prepCanvas($("spectrum"));
    const info = $("spec-info"), bandEl = $("spec-band"), baseEl = $("baseline");
    const arr = specArrays(spec);
    const serverT = get(get(last, "server"), "t"), tRx = get(spec, "t_rx");
    const fresh = linkOk && spec && isNum(serverT) && isNum(tRx) && serverT - tRx < 5;
    if (!arr) {
      info.textContent = "(pas de spectre reçu)";
      bandEl.textContent = "";
      baseEl.classList.add("hidden");
      return;
    }
    const { f, p, ref } = arr;
    info.textContent = fresh ? "" : "(spectre figé : plus de données)";
    const inBaseline = get(spec, "state") === "baseline";
    baseEl.classList.toggle("hidden", !inBaseline);
    if (inBaseline) {
      const prog = get(spec, "baseline_progress");
      const pct = isNum(prog) ? Math.round(Math.min(Math.max(prog, 0), 1) * 100) : 0;
      $("baseline-pct").textContent = pct + " %";
      $("baseline-bar").style.width = pct + "%";
    }

    const L = PLOT_L, R = PLOT_R, T = 8, B = 24;
    const pw = w - L - R, ph = h - T - B;
    if (pw < 10 || ph < 10) return;
    const vals = p.concat(ref || []).filter(isNum);
    if (!vals.length) return;
    let lo = Math.floor((Math.min(...vals) - 5) / 10) * 10, hi = Math.ceil((Math.max(...vals) + 5) / 10) * 10;
    if (hi - lo < 20) hi = lo + 20;
    const axis = freqAxis(f, L, pw);
    const xOf = axis.xOf;
    const yOf = (db) => T + ph * (1 - (db - lo) / (hi - lo));

    for (const [a, b] of axis.gaps) hatch(ctx, a, T, b - a, ph);

    // detected band
    const band = bandOf(spec);
    if (band) {
      const xa = xOf(band[0]), xb = xOf(band[1]);
      ctx.fillStyle = "rgba(255, 23, 68, 0.28)";
      ctx.fillRect(xa, T, Math.max(xb - xa, 2), ph);
      const c = (band[0] + band[1]) / 2, bw = band[1] - band[0];
      const ex = get(spec, "excess_db"), kind = get(spec, "kind");
      bandEl.textContent = "Bande détectée : centre " + fmtMHz(c) + ", largeur " + fmtMHz(bw) +
        (isNum(ex) ? ", +" + fmt(ex, 1) + " dB" : "") + (kind ? " (" + (KINDS[kind] || kind) + ")" : "");
    } else {
      bandEl.textContent = inBaseline ? "" : "Aucune bande détectée";
    }

    ctx.font = "12px system-ui, sans-serif";
    ctx.strokeStyle = "#30363d";
    ctx.fillStyle = "#8b949e";
    ctx.lineWidth = 1;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let db = lo; db <= hi; db += 10) {
      const y = yOf(db);
      ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(L + pw, y); ctx.stroke();
      ctx.fillText(String(db), L - 6, y);
    }
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    let lastLabelX = -Infinity;
    for (const g of axis.segs) {
      const mhzA = g.fa / 1e6, mhzB = g.fb / 1e6;
      const s = niceStepMHz((g.xb - g.xa) / Math.max(mhzB - mhzA, 1e-6));
      for (let m = Math.ceil(mhzA / s) * s; m <= mhzB; m += s) {
        const x = xOf(m * 1e6);
        if (x - lastLabelX < 44) continue;
        ctx.beginPath(); ctx.moveTo(x, T + ph); ctx.lineTo(x, T + ph + 3); ctx.stroke();
        ctx.fillText(String(m), x, T + ph + 4);
        lastLabelX = x;
      }
    }

    function trace(vals, color, width) {
      if (!vals) return;
      ctx.beginPath();
      let open = false;
      for (let i = 0; i < f.length; i++) {
        if (!isNum(vals[i]) || (i > 0 && f[i] - f[i - 1] > GAP_FACTOR * axis.step)) open = false;
        if (!isNum(vals[i])) continue;
        const x = xOf(f[i]), y = yOf(vals[i]);
        open ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        open = true;
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.stroke();
    }
    ctx.save();
    ctx.beginPath(); ctx.rect(L, T, pw, ph); ctx.clip();
    trace(ref, "#8b949e", 1.5);
    trace(p, "#f2cc60", 2);
    ctx.restore();
  }

  // ------------------------------------------------------- waterfall (B2) ---
  // One row per new rsa_spectrum (deduplicated on its `t`), newest on top, WF_ROWS rows
  // (~2 min at 2 spectra/s). Pixels live in an offscreen canvas one column per CSS pixel:
  // a new spectrum scrolls it down by one row (drawImage onto itself) and writes only the
  // new row (putImageData). A full repaint happens only on resize or frequency-grid change.
  const WF_ROWS = 240;
  const WF_REWIND_S = 5;       // t going back further than this: new stream, start over
  const WF_CAL_RANGE = [-110, -50];   // dBm, calibrated receivers (RSA, sim)
  const WF_REL_SPAN = 60;             // dB above (noise - 5 dB) when calibrated=false
  // dark-theme ramp: navy (noise) -> indigo -> magenta -> red -> orange -> pale yellow
  const WF_STOPS = [
    [0.0, [11, 13, 43]], [0.2, [42, 15, 94]], [0.4, [122, 31, 110]],
    [0.6, [196, 54, 61]], [0.8, [240, 138, 36]], [1.0, [255, 245, 160]],
  ];
  const rgba32 = (r, g, b) => ((255 << 24) | (b << 16) | (g << 8) | r) >>> 0;  // little-endian ImageData
  const WF_HATCH_A = rgba32(33, 38, 45), WF_HATCH_B = rgba32(68, 76, 86);
  const WF_NODATA = rgba32(13, 17, 23);
  const WF_MARK = rgba32(0, 229, 255);
  const WF_LUT = (function () {
    const lut = new Uint32Array(256);
    for (let i = 0; i < 256; i++) {
      const x = i / 255;
      let k = 1;
      while (k < WF_STOPS.length - 1 && WF_STOPS[k][0] < x) k++;
      const [xa, ca] = WF_STOPS[k - 1], [xb, cb] = WF_STOPS[k];
      const u = (x - xa) / (xb - xa);
      const c = ca.map((v, j) => Math.round(v + (cb[j] - v) * u));
      lut[i] = rgba32(c[0], c[1], c[2]);
    }
    return lut;
  })();

  const wf = {
    key: null,          // frequency grid + calibrated flag: a change resets the waterfall
    f: null,            // frequency grid (ascending)
    rows: [],           // {t, n, p: Float32Array, band}; oldest first
    lastT: null,
    serial: 0,          // row counter, phases the gap hatching so it scrolls with the rows
    lo: WF_CAL_RANGE[0], hi: WF_CAL_RANGE[1], calibrated: true,
    W: 0, buf: null, bctx: null, rowImg: null, rowU32: null, axis: null, colLo: null, colHi: null,
  };

  function lowerBound(a, v, lo, hi) {   // first i in [lo, hi] with a[i] >= v, else hi + 1
    hi += 1;
    while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < v) lo = m + 1; else hi = m; }
    return lo;
  }

  // For each buffer column, the range of bins it covers (max-hold), or -1 in a gap.
  function wfColumns() {
    const { axis, W, f } = wf;
    const lo = new Int32Array(W).fill(-1), hi = new Int32Array(W).fill(-1);
    for (const g of axis.segs) {
      const ca = Math.max(0, Math.floor(g.xa)), cb = Math.min(W, Math.ceil(g.xb));
      const hzAt = (x) => g.fa + ((Math.min(Math.max(x, g.xa), g.xb) - g.xa) / (g.xb - g.xa)) * (g.fb - g.fa);
      for (let c = ca; c < cb; c++) {
        const ha = hzAt(c), hb = hzAt(c + 1);
        let a = lowerBound(f, ha - axis.step / 2, g.i0, g.i1);
        let b = lowerBound(f, hb + axis.step / 2, g.i0, g.i1) - 1;
        a = Math.min(a, g.i1); b = Math.max(b, g.i0);
        if (a > b) a = b = Math.min(a, b);
        lo[c] = a; hi[c] = b;
      }
    }
    wf.colLo = lo; wf.colHi = hi;
  }

  function wfPaintRow(row) {
    const out = wf.rowU32, W = wf.W, lo = wf.lo, k = 255 / (wf.hi - wf.lo);
    for (let c = 0; c < W; c++) {
      const a = wf.colLo[c];
      if (a < 0) { out[c] = (c + row.n) % 6 < 2 ? WF_HATCH_B : WF_HATCH_A; continue; }
      let v = -Infinity;
      for (let i = a; i <= wf.colHi[c]; i++) if (row.p[i] > v) v = row.p[i];   // NaN never wins
      out[c] = v === -Infinity ? WF_NODATA : WF_LUT[Math.min(255, Math.max(0, Math.round((v - lo) * k)))];
    }
    if (row.band) {
      for (const hz of row.band) {
        const c = Math.floor(wf.axis.xOf(hz));
        if (c >= 0 && c < W) out[c] = WF_MARK;
      }
    }
  }

  // (Re)build the offscreen buffer when the plot width changes; false if not laid out yet.
  function wfLayout() {
    const c = $("waterfall");
    const W = Math.round(Math.max(c.clientWidth, 50) - PLOT_L - PLOT_R);
    if (W < 10 || !wf.f) return false;
    if (W === wf.W && wf.buf) return true;
    wf.W = W;
    if (!wf.buf) wf.buf = document.createElement("canvas");
    wf.buf.width = W;
    wf.buf.height = WF_ROWS;            // also clears it
    wf.bctx = wf.buf.getContext("2d");
    wf.rowImg = wf.bctx.createImageData(W, 1);
    wf.rowU32 = new Uint32Array(wf.rowImg.data.buffer);
    wf.axis = freqAxis(wf.f, 0, W);
    wfColumns();
    const n = wf.rows.length;
    for (let j = 0; j < n; j++) {       // newest row at y = 0
      wfPaintRow(wf.rows[j]);
      wf.bctx.putImageData(wf.rowImg, 0, n - 1 - j);
    }
    return true;
  }

  function wfReset(key, arr, calibrated) {
    wf.key = key;
    wf.f = arr.f;
    wf.rows = [];
    wf.calibrated = calibrated;
    if (calibrated) {
      [wf.lo, wf.hi] = WF_CAL_RANGE;
    } else {                            // relative powers: anchor the fixed scale on the noise floor
      const v = arr.p.filter(isNum).sort((a, b) => a - b);
      const floor = v.length ? v[v.length >> 1] : 0;
      wf.lo = Math.floor((floor - 5) / 5) * 5;
      wf.hi = wf.lo + WF_REL_SPAN;
    }
    wf.W = 0;                           // forces a rebuild of the buffer
    const unit = calibrated ? " dBm" : " dB (relatif)";
    $("wf-lo").textContent = String(wf.lo).replace("-", "−");
    $("wf-hi").textContent = String(wf.hi).replace("-", "−") + unit;
  }

  function wfIngest(spec) {
    if (!spec) return;
    const t = isNum(get(spec, "t")) ? spec.t : get(spec, "t_rx");
    if (!isNum(t)) return;
    const rewind = wf.lastT !== null && t <= wf.lastT - WF_REWIND_S;
    if (wf.lastT !== null && t <= wf.lastT && !rewind) return;   // already drawn
    const arr = specArrays(spec);
    if (!arr) return;
    const calibrated = get(spec, "calibrated") !== false;
    const key = (calibrated ? "c:" : "r:") + arr.f.join(",");
    if (key !== wf.key || rewind) wfReset(key, arr, calibrated);
    wf.lastT = t;
    const row = {
      t,
      n: wf.serial++,
      p: Float32Array.from(arr.p, (v) => (v === null ? NaN : v)),
      band: bandOf(spec),
    };
    wf.rows.push(row);
    if (wf.rows.length > WF_ROWS) wf.rows.shift();
    const fresh = wf.W === 0;
    if (!wfLayout()) return;            // painted at the first layout
    if (fresh) return;                  // wfLayout just painted every row, including this one
    wf.bctx.globalCompositeOperation = "copy";
    wf.bctx.drawImage(wf.buf, 0, 0, wf.W, WF_ROWS - 1, 0, 1, wf.W, WF_ROWS - 1);
    wf.bctx.globalCompositeOperation = "source-over";
    wfPaintRow(row);
    wf.bctx.putImageData(wf.rowImg, 0, 0);
  }

  function drawWaterfall() {
    const { ctx, w, h } = prepCanvas($("waterfall"));
    const L = PLOT_L, R = PLOT_R, T = 2, B = 2;
    const pw = w - L - R, ph = h - T - B;
    if (pw < 10 || ph < 10) return;
    ctx.font = "12px system-ui, sans-serif";
    ctx.fillStyle = "#8b949e";
    if (!wf.rows.length || !wfLayout()) {
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("Chute d'eau : en attente de spectres…", L + pw / 2, T + ph / 2);
      return;
    }
    ctx.fillStyle = "#0d1117";
    ctx.fillRect(L, T, pw, ph);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(wf.buf, 0, 0, wf.W, WF_ROWS, L, T, pw, ph);
    ctx.strokeStyle = "#30363d";
    ctx.lineWidth = 1;
    ctx.strokeRect(L + 0.5, T + 0.5, pw - 1, ph - 1);

    // time axis: label the rows 30, 60, 90... s older than the newest one
    const rowH = ph / WF_ROWS, n = wf.rows.length, newest = wf.rows[n - 1].t;
    ctx.fillStyle = "#8b949e";
    ctx.textAlign = "right";
    ctx.textBaseline = "top";
    ctx.fillText("0 s", L - 6, T);
    ctx.textBaseline = "middle";
    let k = 1;
    for (let j = n - 1; j >= 0; j--) {
      if (newest - wf.rows[j].t < k * 30) continue;
      const y = T + (n - 1 - j + 0.5) * rowH;
      if (y > T + ph - 6) break;
      ctx.fillText("−" + k * 30 + " s", L - 6, y);
      ctx.beginPath(); ctx.moveTo(L - 3, y); ctx.lineTo(L, y); ctx.stroke();
      k++;
    }
  }

  function render() {
    const linkOk = performance.now() - lastRx < STALE_LINK_S * 1000 && ws !== null;
    const st = get(last, "state");
    renderBanner(st, linkOk);
    renderRange(linkOk ? st : null);
    renderFooter(last);
    drawChart();
    drawSpectrum(get(last, "spectrum"), linkOk);
    drawWaterfall();
  }

  // ---------------------------------------------------- calibration (B1) ---
  // Collapsible panel driving /api/calibration*. Same data feeds the footer "Modèles" line.
  const FIT_LABELS = {
    default: "modèle par défaut",
    p0: "P0 seul, n fixé à 2",
    "p0+n": "P0 et n ajustés",
    "p0+n(clamped)": "P0 et n ajustés, n borné",
  };
  const CAL_SECONDS = 15;
  const N_OK = [1.8, 3.0];      // §10.6: expected n range
  const RESIDUAL_WARN_DB = 6;   // a point this far from the fitted model is flagged
  const cal = {
    open: false,
    band: null,                 // selected band key
    busy: false,                // measurement in flight
    confirming: false,
  };

  function storeGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function storeSet(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* ignore */ } }

  function calBands() {
    const b = get(models, "bands");
    return b && typeof b === "object" && !Array.isArray(b) ? b : {};
  }

  function modelPower(m, r) {
    const p0 = get(m, "p0_dbm"), n = get(m, "n"), d0 = isNum(get(m, "d0_m")) && m.d0_m > 0 ? m.d0_m : 1;
    if (!isNum(p0) || !isNum(n) || !isNum(r) || r <= 0) return null;
    return p0 - 10 * n * Math.log10(r / d0);
  }

  function signed(v, digits) {
    if (!isNum(v)) return "—";
    const r = Number(v.toFixed(digits));   // no "−0,0"
    return (r > 0 ? "+" : r < 0 ? "−" : "") + fmt(Math.abs(r), digits);
  }
  function dbm(v) { return isNum(v) ? (v < 0 ? "−" : "") + fmt(Math.abs(v), 1) + " dBm" : "—"; }

  function setCalMsg(text, kind) {
    const el = $("cal-msg");
    el.textContent = text || "";
    el.className = "cal-msg" + (kind ? " " + kind : "");
  }

  function setCalOpen(open) {
    cal.open = open;
    $("cal-panel").classList.toggle("hidden", !open);
    const t = $("cal-toggle");
    t.setAttribute("aria-expanded", open ? "true" : "false");
    t.textContent = open ? "Calibration ▾" : "Calibration ▸";
    storeSet("pf.calOpen", open ? "1" : "0");
    if (open) { renderCalibration(); refreshCalibration(); updateSlant(); }
    else hideConfirm();
  }

  function readInputs() {
    const g = parseFloat($("cal-ground").value), a = parseFloat($("cal-alt").value);
    return { ground: g, alt: a, ok: isNum(g) && isNum(a) && g >= 0 && a >= 0 && (g > 0 || a > 0) };
  }

  function updateSlant() {
    const { ground, alt, ok } = readInputs();
    $("cal-slant").textContent = ok ? fmt(Math.hypot(ground, alt), 1) + " m" : "—";
    for (const chip of document.querySelectorAll(".cal-presets .chip"))
      chip.classList.toggle("active", parseFloat(chip.dataset.ground) === ground);
  }

  function addCell(tr, text, cls) {
    const td = document.createElement("td");
    td.textContent = text;
    if (cls) td.className = cls;
    tr.appendChild(td);
    return td;
  }

  function renderCalibration() {
    const bands = calBands();
    const keys = Object.keys(bands);
    if (!cal.band || !(cal.band in bands)) {
      // prefer the band currently detected, then a band that already has points
      const f = get(get(last, "state"), "f_center_hz");
      const live = isNum(f) ? (f < 4e9 ? "2g4" : "5g8") : null;   // same split as pf.config.band_key
      cal.band = (live in bands ? live : null) ||
        keys.find((k) => (get(bands[k], "points") || []).length) || keys[0] || null;
    }

    const tabs = $("cal-tabs");
    tabs.textContent = "";
    for (const k of keys) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", k === cal.band ? "true" : "false");
      const npts = (get(bands[k], "points") || []).length;
      btn.textContent = "Bande " + k + " (" + npts + " point" + (npts > 1 ? "s" : "") + ")";
      btn.addEventListener("click", () => { cal.band = k; hideConfirm(); renderCalibration(); });
      tabs.appendChild(btn);
    }

    const entry = cal.band ? bands[cal.band] : null;
    const m = get(entry, "model");
    const pts = Array.isArray(get(entry, "points")) ? entry.points : [];
    const modelEl = $("cal-model"), body = $("cal-points");
    modelEl.textContent = "";
    body.textContent = "";
    if (!entry) {
      modelEl.textContent = models ? "Aucune bande connue." : "Calibration indisponible (serveur injoignable ou sans API de calibration).";
    } else {
      const line1 = document.createElement("div");
      const big = document.createElement("span");
      big.className = "big";
      big.textContent = "P0 " + dbm(get(m, "p0_dbm")) + " · n " + fmt(get(m, "n"), 2) + " · σ " + fmt(get(m, "sigma_db"), 1) + " dB";
      line1.appendChild(big);
      const tag = document.createElement("span");
      const fit = get(m, "fit") || "default";
      tag.className = "tag" + (get(m, "source") === "calibrated" ? " cal" : "");
      tag.textContent = FIT_LABELS[fit] || fit;
      line1.appendChild(tag);
      modelEl.appendChild(line1);

      const notes = [];
      const d0 = get(m, "d0_m");
      if (isNum(d0)) notes.push("P0 = puissance à " + fmt(d0, 0) + " m");
      // residual of each point against the model in use (the fitted one once calibrated)
      const res = pts.map((p) => {
        const e = modelPower(m, get(p, "range_m"));
        return isNum(e) && isNum(get(p, "p_dbm")) ? p.p_dbm - e : null;
      });
      const rv = res.filter(isNum);
      let warn = null;
      if (rv.length) {
        const rms = Math.sqrt(rv.reduce((s, v) => s + v * v, 0) / rv.length);
        notes.push("résidu quadratique moyen " + fmt(rms, 1) + " dB");
        if (rv.length >= 2 && rms >= 4) warn = "résidu élevé (attendu sous 4 dB) : un point est peut-être aberrant";
      }
      const n = get(m, "n");
      if (fit.startsWith("p0+n") && isNum(n) && (n < N_OK[0] || n > N_OK[1]))
        warn = "n hors de la plage attendue (" + fmt(N_OK[0], 1) + " à " + fmt(N_OK[1], 1) + ") : réinitialiser la bande et recommencer";
      const line2 = document.createElement("div");
      line2.className = "muted";
      line2.textContent = notes.join(" · ");
      modelEl.appendChild(line2);
      if (warn) {
        const w = document.createElement("div");
        w.className = "warn";
        w.textContent = "⚠ " + warn;
        modelEl.appendChild(w);
      }

      if (!pts.length) {
        const tr = document.createElement("tr");
        addCell(tr, "Aucun point mesuré pour cette bande.", "empty").colSpan = 6;
        body.appendChild(tr);
      }
      pts.forEach((p, i) => {
        const tr = document.createElement("tr");
        const r = res[i];
        addCell(tr, String(i + 1));
        addCell(tr, isNum(get(p, "range_m")) ? fmt(p.range_m, 1) + " m" : "—");
        addCell(tr, dbm(get(p, "p_dbm")));
        addCell(tr, isNum(get(p, "p_std_db")) ? fmt(p.p_std_db, 1) + " dB" : "—");
        addCell(tr, isNum(get(p, "n_samples")) ? String(p.n_samples) : "—");
        addCell(tr, isNum(r) ? signed(r, 1) + " dB" : "—", isNum(r) && Math.abs(r) >= RESIDUAL_WARN_DB ? "warn" : "");
        const t = get(p, "t");
        if (isNum(t)) tr.title = "Mesuré le " + new Date(t * 1000).toLocaleString("fr-FR");
        body.appendChild(tr);
      });
    }
    const rb = $("cal-reset");
    rb.textContent = cal.band ? "Réinitialiser la bande " + cal.band : "Réinitialiser la bande";
    rb.disabled = !cal.band || cal.busy;
  }

  async function refreshCalibration() {
    try {
      const r = await fetch("/api/calibration", { cache: "no-store" });
      models = r.ok ? await r.json() : null;
    } catch (e) {
      models = null;
    }
    if (cal.open) renderCalibration();
  }

  async function errorText(r) {
    try { const j = await r.json(); return get(j, "error") || null; } catch (e) { return null; }
  }

  async function measure(ev) {
    ev.preventDefault();
    if (cal.busy) return;
    const { ground, alt, ok } = readInputs();
    if (!ok) { setCalMsg("Distance au sol et altitude invalides (positives, au moins une non nulle).", "err"); return; }
    cal.busy = true;
    hideConfirm();
    const btn = $("cal-measure");
    btn.disabled = true;
    $("cal-reset").disabled = true;
    const slant = fmt(Math.hypot(ground, alt), 1);
    const t0 = performance.now();
    const tick = () => {
      const left = Math.ceil(CAL_SECONDS - (performance.now() - t0) / 1000);
      btn.textContent = left > 0 ? "Mesure… " + left + " s" : "Calcul…";
    };
    setCalMsg("Mesure en cours à " + slant + " m (oblique) : garder le drone immobile.", "busy");
    tick();
    const timer = setInterval(tick, 250);
    try {
      const r = await fetch("/api/calibration/point", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ground_m: ground, alt_m: alt, seconds: CAL_SECONDS }),
      });
      if (r.status === 409) {
        let body = null;
        try { body = await r.json(); } catch (e) { /* ignore */ }
        const count = get(body, "count");
        if (get(body, "busy") === true) {
          setCalMsg("Une mesure est déjà en cours (lancée depuis un autre onglet ou poste) : attendre sa fin, puis recommencer.", "busy");
        } else setCalMsg("Pas assez de messages passifs détectés" +
          (isNum(count) ? " (" + count + " reçu" + (count > 1 ? "s" : "") + ", il en faut au moins 5)" : "") +
          ". Vérifier que la pastille « Passif » est verte et que le drone émet, puis recommencer.", "err");
      } else if (!r.ok) {
        const e = await errorText(r);
        setCalMsg("Échec de la mesure (" + r.status + ")" + (e ? " : " + e : "") + ".", "err");
      } else {
        const j = await r.json();
        const p = get(j, "point"), m = get(j, "model");
        if (get(j, "band")) cal.band = j.band;
        setCalMsg("Point ajouté (bande " + cal.band + ") : " + fmt(get(p, "range_m"), 1) + " m, " + dbm(get(p, "p_dbm")) +
          " ± " + fmt(get(p, "p_std_db"), 1) + " dB sur " + get(p, "n_samples") + " messages. Nouveau modèle : P0 " +
          dbm(get(m, "p0_dbm")) + ", n " + fmt(get(m, "n"), 2) + ".", "ok");
      }
    } catch (e) {
      setCalMsg("Serveur injoignable pendant la mesure.", "err");
    } finally {
      clearInterval(timer);
      cal.busy = false;
      btn.disabled = false;
      btn.textContent = "Mesurer " + CAL_SECONDS + " s";
      await refreshCalibration();
      renderCalibration();
    }
  }

  function hideConfirm() {
    cal.confirming = false;
    $("cal-confirm").classList.add("hidden");
  }

  function askReset() {
    if (!cal.band || cal.busy) return;
    const n = (get(calBands()[cal.band], "points") || []).length;
    $("cal-confirm-text").textContent = "Effacer " + (n ? "les " + n + " point" + (n > 1 ? "s" : "") : "la calibration") +
      " de la bande " + cal.band + " et revenir au modèle par défaut ?";
    cal.confirming = true;
    $("cal-confirm").classList.remove("hidden");
    $("cal-confirm-no").focus();
  }

  async function doReset() {
    const band = cal.band;
    hideConfirm();
    if (!band || cal.busy) return;
    try {
      const r = await fetch("/api/calibration/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ band: band }),
      });
      if (r.ok) setCalMsg("Bande " + band + " réinitialisée : modèle par défaut.", "ok");
      else {
        const e = await errorText(r);
        setCalMsg("Réinitialisation refusée (" + r.status + ")" + (e ? " : " + e : "") + ".", "err");
      }
    } catch (e) {
      setCalMsg("Serveur injoignable.", "err");
    }
    await refreshCalibration();
  }

  $("cal-toggle").addEventListener("click", () => setCalOpen(!cal.open));
  $("cal-close").addEventListener("click", () => setCalOpen(false));
  $("cal-form").addEventListener("submit", measure);
  $("cal-ground").addEventListener("input", updateSlant);
  $("cal-alt").addEventListener("input", updateSlant);
  for (const chip of document.querySelectorAll(".cal-presets .chip")) {
    chip.addEventListener("click", () => { $("cal-ground").value = chip.dataset.ground; updateSlant(); });
  }
  $("cal-reset").addEventListener("click", askReset);
  $("cal-confirm-yes").addEventListener("click", doReset);
  $("cal-confirm-no").addEventListener("click", hideConfirm);
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    if (cal.confirming) hideConfirm();
    else if (cal.open) setCalOpen(false);
  });

  // ---------------------------------------------------------- alarm, B5 ---
  // Fires on the *transition* to verdict "confirmed": full-screen blinking banner for ~5 s plus a
  // WebAudio beep (oscillator, no audio file). A soft single beep on the first "passive".
  // Re-armed only after verdict "none" has held for REARM_NONE_S. Toggle remembered in localStorage.
  const ALERT_OVERLAY_S = 5;
  const REARM_NONE_S = 10;
  const alertSt = {
    enabled: storeGet("pf.alert") !== "0",
    armedConfirmed: true,     // next "confirmed" fires the full alert
    armedPassive: true,       // next "passive" fires the soft beep
    noneSince: null,          // performance.now() when verdict became "none"
    overlayTimer: null,
  };
  let audioCtx = null;

  function audio() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      try { audioCtx = new AC(); } catch (e) { return null; }
      audioCtx.onstatechange = renderAlertToggle;
    }
    return audioCtx;
  }
  function audioBlocked() {
    const ctx = audio();
    return !!ctx && ctx.state !== "running";
  }
  function unlockAudio() {
    const ctx = audio();
    if (ctx && ctx.state !== "running") {
      ctx.resume().then(renderAlertToggle, renderAlertToggle);
    }
  }
  // beeps: [[start_s, duration_s, freq_hz], ...] relative to now
  function beep(pattern, volume) {
    const ctx = audio();
    if (!ctx || ctx.state !== "running") return;
    const t0 = ctx.currentTime + 0.02;
    for (const [dt, dur, f] of pattern) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.type = "square";
      osc.frequency.value = f;
      const a = t0 + dt, b = a + dur;
      g.gain.setValueAtTime(0, a);
      g.gain.linearRampToValueAtTime(volume, a + 0.01);
      g.gain.setValueAtTime(volume, b - 0.02);
      g.gain.linearRampToValueAtTime(0, b);
      osc.connect(g).connect(ctx.destination);
      osc.start(a);
      osc.stop(b + 0.01);
    }
  }
  const BEEP_CONFIRMED = [[0, 0.18, 1046], [0.25, 0.18, 1046], [0.5, 0.18, 1046], [0.9, 0.35, 1318]];
  const BEEP_PASSIVE = [[0, 0.12, 784]];

  function showOverlay() {
    $("alert-overlay").classList.remove("hidden");
    clearTimeout(alertSt.overlayTimer);
    alertSt.overlayTimer = setTimeout(hideOverlay, ALERT_OVERLAY_S * 1000);
  }
  function hideOverlay() {
    clearTimeout(alertSt.overlayTimer);
    alertSt.overlayTimer = null;
    $("alert-overlay").classList.add("hidden");
  }

  function alertOnVerdict(v) {
    const now = performance.now();
    if (v === "none") {
      if (alertSt.noneSince === null) alertSt.noneSince = now;
      if (now - alertSt.noneSince >= REARM_NONE_S * 1000) {
        alertSt.armedConfirmed = true;
        alertSt.armedPassive = true;
      }
      return;
    }
    alertSt.noneSince = null;
    if (v === "confirmed" && alertSt.armedConfirmed) {
      alertSt.armedConfirmed = false;
      alertSt.armedPassive = false;     // no soft beep once the full alarm has fired
      if (alertSt.enabled) {
        showOverlay();
        beep(BEEP_CONFIRMED, 0.25);
      }
    } else if (v === "passive" && alertSt.armedPassive) {
      alertSt.armedPassive = false;
      if (alertSt.enabled) beep(BEEP_PASSIVE, 0.15);
    }
  }

  function renderAlertToggle() {
    const btn = $("alert-toggle");
    btn.textContent = alertSt.enabled ? "Alerte : activée" : "Alerte : coupée";
    btn.setAttribute("aria-pressed", alertSt.enabled ? "true" : "false");
    setClass(btn, "alert-toggle", alertSt.enabled ? "on" : "off");
    $("alert-hint").classList.toggle("hidden", !(alertSt.enabled && audioBlocked()));
  }

  $("alert-toggle").addEventListener("click", () => {
    if (alertSt.enabled && audioBlocked()) {
      unlockAudio();                    // first click with sound blocked: just unlock
    } else {
      alertSt.enabled = !alertSt.enabled;
      storeSet("pf.alert", alertSt.enabled ? "1" : "0");
      if (alertSt.enabled) unlockAudio();
      else hideOverlay();
    }
    renderAlertToggle();
  });
  $("alert-overlay").addEventListener("click", hideOverlay);
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hideOverlay(); });
  // any user gesture on the page may unlock audio (browsers require one)
  for (const evName of ["pointerdown", "keydown"]) {
    document.addEventListener(evName, (ev) => {
      // the toggle handles its own clicks: unlocking here first would make that click mute instead
      if (alertSt.enabled && !$("alert-toggle").contains(ev.target)) unlockAudio();
    }, { capture: true });
  }
  renderAlertToggle();

  // ----------------------------------------------------------- bootstrap ---

  $("reset").addEventListener("click", () => {
    fetch("/api/track/reset", { method: "POST" }).catch(() => {});
  });
  window.addEventListener("resize", () => { try { render(); } catch (e) { console.error(e); } });
  setInterval(() => { try { render(); } catch (e) { console.error(e); } }, 1000);
  setInterval(() => { if (!cal.busy) refreshCalibration(); }, 10000);
  refreshCalibration();
  if (storeGet("pf.calOpen") === "1") setCalOpen(true);
  connect();
  render();
})();
