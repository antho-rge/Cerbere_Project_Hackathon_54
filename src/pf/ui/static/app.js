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

  // ----------------------------------------------------------- bootstrap ---
  async function fetchModels() {
    try {
      const r = await fetch("/api/calibration", { cache: "no-store" });
      models = r.ok ? await r.json() : null;
    } catch (e) {
      models = null;
    }
  }

  $("reset").addEventListener("click", () => {
    fetch("/api/track/reset", { method: "POST" }).catch(() => {});
  });
  window.addEventListener("resize", () => { try { render(); } catch (e) { console.error(e); } });
  setInterval(() => { try { render(); } catch (e) { console.error(e); } }, 1000);
  setInterval(fetchModels, 10000);
  fetchModels();
  connect();
  render();
})();
