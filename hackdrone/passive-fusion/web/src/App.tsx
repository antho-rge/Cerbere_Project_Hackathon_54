import { useEffect } from "react";
import { AlertOverlay } from "./components/AlertOverlay";
import { Drawer } from "./components/Drawer";
import { RangeChart } from "./components/RangeChart";
import { SpectrumPanel } from "./components/SpectrumPanel";
import { ThreatPanel } from "./components/ThreatPanel";
import { TopBar } from "./components/TopBar";
import { hideOverlay, installAudioUnlock } from "./lib/alert";
import { setView, useView, type DrawerId } from "./lib/store";

const KEYS: Record<string, DrawerId> = { c: "cal", s: "sigint", d: "diag" };

export function App() {
  useEffect(() => {
    installAudioUnlock(() => document.getElementById("alert-toggle"));
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        if (useView.getState().overlay) hideOverlay();
        else setView({ drawer: null });
        return;
      }
      const t = ev.target as HTMLElement | null;
      if (ev.ctrlKey || ev.metaKey || ev.altKey || (t && /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName))) return;
      const d = KEYS[ev.key.toLowerCase()];
      if (d) setView({ drawer: useView.getState().drawer === d ? null : d });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="app">
      <TopBar />
      <main className="grid">
        <ThreatPanel />
        <RangeChart />
        <SpectrumPanel />
      </main>
      <Drawer />
      <AlertOverlay />
      <div className="scanlines" aria-hidden="true" />
    </div>
  );
}
