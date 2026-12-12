import { useEffect, useState } from "react";
import { toggleAlert } from "../lib/alert";
import { isNum } from "../lib/format";
import { setView, useFeed, useView, type DrawerId } from "../lib/store";

const SILENT_S = 2; // a source silent for longer is shown off

function Sensor({ label, on, title }: { label: string; on: boolean; title: string }) {
  return (
    <span className={"sensor " + (on ? "on" : "off")} title={title}>
      <i className="led" />
      {label}
    </span>
  );
}

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return <span className="clock">{now.toLocaleTimeString("fr-FR", { hour12: false })}</span>;
}

const DRAWERS: [Exclude<DrawerId, null>, string, string][] = [
  ["sigint", "SIGINT", "Canal, décodage, capture (S)"],
  ["cal", "CALIB", "Calibration en vol (C)"],
  ["diag", "DIAG", "État des capteurs et du modèle (D)"],
];

export function TopBar() {
  const linkOk = useFeed((s) => s.linkOk);
  const health = useFeed((s) => s.last?.state?.health);
  const drawer = useView((s) => s.drawer);
  const alertEnabled = useView((s) => s.alertEnabled);
  const audioBlocked = useView((s) => s.audioBlocked);
  const live = (src: string) => {
    const age = health?.[src]?.age_s;
    return linkOk && isNum(age) && age <= SILENT_S;
  };

  return (
    <header className="topbar">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">◢◤</span>
        <span className="brand-name">PASSIVE·FUSION</span>
        <span className="brand-sub">C-UAS / DÉTECTION DRONE</span>
      </div>
      <div className="sensors" aria-label="Capteurs">
        <Sensor label="PASSIF" on={live("rsa")} title="Récepteur passif : messages reçus depuis moins de 2 s" />
        <Sensor label="RADAR" on={live("radar")} title="Radar Doppler : messages reçus depuis moins de 2 s" />
        <Sensor label="LIAISON" on={linkOk} title="Connexion au serveur de fusion" />
      </div>
      <div className="topbar-right">
        <Clock />
        <button
          id="alert-toggle"
          type="button"
          className={"btn alert-toggle " + (alertEnabled ? (audioBlocked ? "blocked" : "on") : "off")}
          aria-pressed={alertEnabled}
          onClick={toggleAlert}
          title={alertEnabled && audioBlocked ? "Cliquer pour activer le son" : "Alarme sonore et visuelle"}
        >
          {alertEnabled ? (audioBlocked ? "ALERTE · SON BLOQUÉ" : "ALERTE ON") : "ALERTE OFF"}
        </button>
        <nav className="drawer-nav">
          {DRAWERS.map(([id, label, title]) => (
            <button
              key={id}
              type="button"
              className={"btn " + (drawer === id ? "on" : "")}
              aria-expanded={drawer === id}
              title={title}
              onClick={() => setView({ drawer: drawer === id ? null : id })}
            >
              {label}
            </button>
          ))}
        </nav>
      </div>
    </header>
  );
}
