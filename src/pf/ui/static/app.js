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
    $("range").textContent = isNum(r) ? fmtRange(r) + " m" + (isNum(s) ? " ± " + fmtRange(s) + " m" : "") : "— m";
    const motion = $("motion");
    const ap = get(st, "approaching"), v = get(st, "v_radial_mps"), eta = get(st, "eta_s");
    if (ap === true) {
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
    $("coast").classList.toggle("hidden", get(st, "status") !== "coasting");
    const parts = [];
    const f = get(st, "f_center_hz"), bw = get(st, "bw_hz"), p = get(st, "p_dbm");
    if (isNum(f)) parts.push(fmtMHz(f) + (isNum(bw) ? " · " + fmtMHz(bw) : ""));
    if (isNum(p)) parts.push(fmt(p, 1) + " dBm");
    const pr = get(st, "passive_range_m"), rr = get(st, "radar_range_m");
    if (isNum(pr)) parts.push("passif " + fmtRange(pr) + " m" +
      (isNum(get(st, "passive_range_sigma_m")) ? " ± " + fmtRange(st.passive_range_sigma_m) : ""));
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

  function drawSpectrum(spec, linkOk) {
    const { ctx, w, h } = prepCanvas($("spectrum"));
    const info = $("spec-info"), bandEl = $("spec-band"), baseEl = $("baseline");
    const f = get(spec, "f_hz"), p = get(spec, "p_dbm"), ref = get(spec, "ref_dbm");
    const serverT = get(get(last, "server"), "t"), tRx = get(spec, "t_rx");
    const fresh = linkOk && spec && isNum(serverT) && isNum(tRx) && serverT - tRx < 5;
    if (!spec || !Array.isArray(f) || !Array.isArray(p) || f.length < 2) {
      info.textContent = "(pas de spectre reçu)";
      bandEl.textContent = "";
      baseEl.classList.add("hidden");
      return;
    }
    info.textContent = fresh ? "" : "(spectre figé : plus de données)";
    const inBaseline = get(spec, "state") === "baseline";
    baseEl.classList.toggle("hidden", !inBaseline);
    if (inBaseline) {
      const prog = get(spec, "baseline_progress");
      const pct = isNum(prog) ? Math.round(Math.min(Math.max(prog, 0), 1) * 100) : 0;
      $("baseline-pct").textContent = pct + " %";
      $("baseline-bar").style.width = pct + "%";
    }

    const L = 56, R = 12, T = 8, B = 24;
    const pw = w - L - R, ph = h - T - B;
    if (pw < 10 || ph < 10) return;
    const fNum = f.filter(isNum);
    if (fNum.length < 2) return;
    const f0 = Math.min(...fNum), f1 = Math.max(...fNum);
    const vals = p.concat(Array.isArray(ref) ? ref : []).filter(isNum);
    if (!vals.length || f1 <= f0) return;
    let lo = Math.floor((Math.min(...vals) - 5) / 10) * 10, hi = Math.ceil((Math.max(...vals) + 5) / 10) * 10;
    if (hi - lo < 20) hi = lo + 20;
    const xOf = (hz) => L + pw * (hz - f0) / (f1 - f0);
    const yOf = (db) => T + ph * (1 - (db - lo) / (hi - lo));

    // detected band
    const band = get(spec, "band_hz");
    if (Array.isArray(band) && band.length === 2 && isNum(band[0]) && isNum(band[1])) {
      const a = Math.max(Math.min(band[0], band[1]), f0), b = Math.min(Math.max(band[0], band[1]), f1);
      if (b > a) {
        ctx.fillStyle = "rgba(255, 23, 68, 0.28)";
        ctx.fillRect(xOf(a), T, Math.max(xOf(b) - xOf(a), 2), ph);
      }
      const c = (band[0] + band[1]) / 2, bw = Math.abs(band[1] - band[0]);
      const ex = get(spec, "excess_db"), kind = get(spec, "kind");
      bandEl.textContent = "Bande détectée : centre " + fmtMHz(c) + ", largeur " + fmtMHz(bw) +
        (isNum(ex) ? ", +" + fmt(ex, 1) + " dB" : "") + (kind ? " (" + kind + ")" : "");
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
    for (let i = 0; i <= 4; i++) {
      const hz = f0 + (f1 - f0) * i / 4;
      ctx.fillText(fmt(hz / 1e6, 0), xOf(hz), T + ph + 4);
    }

    function trace(arr, color, width) {
      if (!Array.isArray(arr)) return;
      ctx.beginPath();
      let open = false;
      const n = Math.min(arr.length, f.length);
      for (let i = 0; i < n; i++) {
        if (!isNum(arr[i]) || !isNum(f[i])) { open = false; continue; }
        const x = xOf(f[i]), y = yOf(arr[i]);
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

  function render() {
    const linkOk = performance.now() - lastRx < STALE_LINK_S * 1000 && ws !== null;
    const st = get(last, "state");
    renderBanner(st, linkOk);
    renderRange(linkOk ? st : null);
    renderFooter(last);
    drawChart();
    drawSpectrum(get(last, "spectrum"), linkOk);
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
        let count = null;
        try { count = get(await r.json(), "count"); } catch (e) { /* ignore */ }
        setCalMsg("Pas assez de messages passifs détectés" +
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
