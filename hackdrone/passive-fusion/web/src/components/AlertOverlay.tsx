import { hideOverlay } from "../lib/alert";
import { useView } from "../lib/store";

export function AlertOverlay() {
  const overlay = useView((s) => s.overlay);
  if (!overlay) return null;
  return (
    <div className="alert-overlay" role="alert" aria-live="assertive" onClick={hideOverlay}>
      <div className="alert-frame">
        <div className="alert-kicker">/// ALERTE ///</div>
        <div className="alert-title">DRONE CONFIRMÉ</div>
        <div className="alert-sub">passif + radar — cliquer ou Échap pour fermer</div>
      </div>
    </div>
  );
}
