import { setView, useView } from "../lib/store";
import { CalibrationPanel } from "./CalibrationPanel";
import { DiagPanel } from "./DiagPanel";
import { SigintPanel } from "./SigintPanel";

const TITLES = { cal: "CALIBRATION EN VOL", sigint: "SIGINT — CANAL & DÉCODAGE", diag: "DIAGNOSTIC" } as const;

/** Side sheet, non-modal: the main view stays visible and live behind it. */
export function Drawer() {
  const drawer = useView((s) => s.drawer);
  if (!drawer) return null;
  return (
    <aside className="drawer" aria-label={TITLES[drawer]}>
      <header className="drawer-head">
        <h2>
          <span className="panel-code">▌</span>
          {TITLES[drawer]}
        </h2>
        <button type="button" className="btn ghost" onClick={() => setView({ drawer: null })} aria-label="Fermer">
          ✕
        </button>
      </header>
      <div className="drawer-body">
        {drawer === "cal" && <CalibrationPanel />}
        {drawer === "sigint" && <SigintPanel />}
        {drawer === "diag" && <DiagPanel />}
      </div>
    </aside>
  );
}

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="dsec">
      <h3>{title}</h3>
      {children}
    </section>
  );
}
