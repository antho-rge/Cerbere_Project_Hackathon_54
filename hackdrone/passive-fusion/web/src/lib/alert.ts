// Confirmed-detection alarm (B5). Fires on the *transition* to verdict "confirmed": full-screen blinking banner for
// ~5 s plus a WebAudio beep (oscillator, no audio file). A soft single beep on the first "passive". Re-armed only
// after verdict "none" has held for REARM_NONE_S. The on/off toggle is remembered in localStorage ("pf.alert").
import { storeSet } from "./format";
import { setView, useView } from "./store";

export const ALERT_OVERLAY_S = 5;
export const REARM_NONE_S = 10;

const st = {
  armedConfirmed: true, // next "confirmed" fires the full alert
  armedPassive: true, // next "passive" fires the soft beep
  noneSince: null as number | null, // performance.now() when verdict became "none"
  overlayTimer: 0 as number | ReturnType<typeof setTimeout>,
};

let audioCtx: AudioContext | null = null;

function audio(): AudioContext | null {
  if (!audioCtx) {
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AC) return null;
    try {
      audioCtx = new AC();
    } catch {
      return null;
    }
    audioCtx.onstatechange = syncBlocked;
  }
  return audioCtx;
}

function syncBlocked() {
  const ctx = audio();
  setView({ audioBlocked: !!ctx && ctx.state !== "running" });
}

export function unlockAudio() {
  const ctx = audio();
  if (ctx && ctx.state !== "running") ctx.resume().then(syncBlocked, syncBlocked);
  else syncBlocked();
}

type Beep = [start_s: number, duration_s: number, freq_hz: number];
const BEEP_CONFIRMED: Beep[] = [[0, 0.18, 1046], [0.25, 0.18, 1046], [0.5, 0.18, 1046], [0.9, 0.35, 1318]];
const BEEP_PASSIVE: Beep[] = [[0, 0.12, 784]];

function beep(pattern: Beep[], volume: number) {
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

export function showOverlay() {
  setView({ overlay: true });
  clearTimeout(st.overlayTimer);
  st.overlayTimer = setTimeout(hideOverlay, ALERT_OVERLAY_S * 1000);
}

export function hideOverlay() {
  clearTimeout(st.overlayTimer);
  setView({ overlay: false });
}

export function alertOnVerdict(v: unknown) {
  const now = performance.now();
  if (v === "none") {
    if (st.noneSince === null) st.noneSince = now;
    if (now - st.noneSince >= REARM_NONE_S * 1000) {
      st.armedConfirmed = true;
      st.armedPassive = true;
    }
    return;
  }
  st.noneSince = null;
  const enabled = useView.getState().alertEnabled;
  if (v === "confirmed" && st.armedConfirmed) {
    st.armedConfirmed = false;
    st.armedPassive = false; // no soft beep once the full alarm has fired
    if (enabled) {
      showOverlay();
      beep(BEEP_CONFIRMED, 0.25);
    }
  } else if (v === "passive" && st.armedPassive) {
    st.armedPassive = false;
    if (enabled) beep(BEEP_PASSIVE, 0.15);
  }
}

/** Toggle button: first click while sound is blocked by the browser only unlocks it. */
export function toggleAlert() {
  const { alertEnabled, audioBlocked } = useView.getState();
  if (alertEnabled && audioBlocked) {
    unlockAudio();
    return;
  }
  const next = !alertEnabled;
  setView({ alertEnabled: next });
  storeSet("pf.alert", next ? "1" : "0");
  if (next) unlockAudio();
  else hideOverlay();
}

/** Any user gesture may unlock audio (browsers require one); the toggle handles its own clicks. */
export function installAudioUnlock(toggle: () => HTMLElement | null) {
  const h = (ev: Event) => {
    const t = toggle();
    if (useView.getState().alertEnabled && !(t && t.contains(ev.target as Node))) unlockAudio();
  };
  document.addEventListener("pointerdown", h, { capture: true });
  document.addEventListener("keydown", h, { capture: true });
  // Created now so that the "sound blocked" hint shows before the first gesture.
  syncBlocked();
}
