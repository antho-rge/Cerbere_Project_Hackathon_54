import type { Connection } from "../net/connection.ts";
import type { AppStore } from "../state/appState.ts";
import { primaryTrack } from "../state/appState.ts";
import { h, setText } from "../ui/dom.ts";
import { formatAzimuth, formatDeg } from "../ui/format.ts";
import { SweepRecorder, type SweepResult } from "../sensors/sweep.ts";
import { readSignal } from "./guidance.ts";

export function bearingDialog(store: AppStore, connection: Connection): { dialog: HTMLDialogElement; open: () => void } {
  const recorder = new SweepRecorder();
  const canvas = h("canvas", { class: "polaire", width: 520, height: 520, role: "img", "aria-label": "Diagramme polaire de la puissance reçue" });
  const status = h("p", { class: "releve-etat", role: "status" });
  const resultText = h("p", { class: "releve-resultat" });
  let isRecording = false;
  const startButton = h("button", { type: "button" }, "Démarrer le balayage");
  const sendButton = h("button", { type: "button", class: "principal" }, "Envoyer le relèvement");
  const dialog = h(
    "dialog",
    { class: "feuille-dialogue releve", "aria-label": "Relèvement par balayage" },
    h("h2", {}, "Relèvement"),
    h("p", { class: "aide" }, "Tiens le téléphone devant toi et tourne sur toi-même lentement, un tour complet en 20 secondes. Le maximum de signal donne la direction."),
    canvas,
    status,
    resultText,
    h("div", { class: "rangee" }, startButton, sendButton),
    h("form", { method: "dialog" }, h("button", { type: "submit" }, "Fermer")),
  );
  startButton.addEventListener("click", () => {
    isRecording = !isRecording;
    if (isRecording) recorder.reset();
    startButton.textContent = isRecording ? "Arrêter" : "Recommencer";
    draw();
  });
  sendButton.addEventListener("click", () => {
    const result = recorder.result();
    const state = store.get();
    if (!result) return;
    const track = primaryTrack(state);
    const node = readSignal(state).node;
    const isSent = connection.send({
      type: "bearing",
      nodeId: state.selfNodeId,
      t: connection.serverNow(),
      freqHz: track?.freqHz ?? node?.taskCenterHz ?? 868_400_000,
      azimuthDeg: Math.round(result.azimuthDeg * 10) / 10,
      sigmaDeg: Math.round(result.sigmaDeg),
      method: "sweep",
    });
    setText(status, isSent ? `Relèvement ${formatAzimuth(result.azimuthDeg)}° envoyé au serveur.` : "Pas de liaison : relèvement non envoyé.");
  });

  const draw = () => {
    const result = recorder.result();
    drawPolar(canvas, recorder.values(), store.get().aim?.aimAzimuthDeg ?? null, result);
    sendButton.disabled = result === null;
    setText(resultText, result ? `Maximum au ${formatAzimuth(result.azimuthDeg)}°, largeur ±${formatDeg(result.sigmaDeg)}, couverture ${Math.round(result.coverage * 100)} %` : "Pas encore assez de mesures.");
  };

  store.subscribe((state, previous) => {
    if (!dialog.open) return;
    if (state.aim === previous.aim && state.server === previous.server && state.feeds === previous.feeds) return;
    const signal = readSignal(state);
    if (!state.aim) setText(status, "Boussole inactive : active les capteurs d'abord.");
    else if (signal.rssiDb === null) setText(status, "Aucun signal radio lié à ce téléphone. Attache un SDR virtuel ou un RTL-SDR.");
    else setText(status, isRecording ? `Mesure en cours : ${Math.round(signal.rssiDb)} dB au ${formatAzimuth(state.aim.aimAzimuthDeg)}°` : "Prêt.");
    if (isRecording && state.aim && signal.rssiDb !== null) recorder.add(state.aim.aimAzimuthDeg, signal.rssiDb);
    draw();
  });
  document.body.append(dialog);
  return {
    dialog,
    open: () => {
      dialog.showModal();
      draw();
    },
  };
}

function drawPolar(canvas: HTMLCanvasElement, values: readonly (number | null)[], headingDeg: number | null, result: SweepResult | null): void {
  const context = canvas.getContext("2d");
  if (!context) return;
  const styles = getComputedStyle(canvas);
  const ink = styles.getPropertyValue("--encre").trim() || "#1d2a1f";
  const soft = styles.getPropertyValue("--encre-3").trim() || "#899097";
  const threat = styles.getPropertyValue("--menace").trim() || "#c2127a";
  const hydro = styles.getPropertyValue("--hydro").trim() || "#2f6f96";
  const size = canvas.width;
  const center = size / 2;
  const radius = size / 2 - 34;
  context.clearRect(0, 0, size, size);
  context.lineWidth = 1;
  context.strokeStyle = soft;
  for (let ring = 1; ring <= 4; ring += 1) {
    context.beginPath();
    context.arc(center, center, (radius * ring) / 4, 0, Math.PI * 2);
    context.stroke();
  }
  context.fillStyle = ink;
  context.font = '600 22px "Satoshi", sans-serif';
  context.textAlign = "center";
  context.textBaseline = "middle";
  [["N", 0], ["E", 90], ["S", 180], ["O", 270]].forEach(([label, angle]) => {
    const radians = ((angle as number) * Math.PI) / 180;
    context.fillText(label as string, center + Math.sin(radians) * (radius + 20), center - Math.cos(radians) * (radius + 20));
  });
  const filled = values.filter((value): value is number => value !== null);
  if (filled.length > 0) {
    const max = Math.max(...filled);
    const min = Math.min(...filled, max - 30);
    context.beginPath();
    values.forEach((value, index) => {
      const level = value === null ? 0 : (value - min) / Math.max(1, max - min);
      const radians = ((index + 0.5) * 5 * Math.PI) / 180;
      const x = center + Math.sin(radians) * radius * level;
      const y = center - Math.cos(radians) * radius * level;
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.closePath();
    context.fillStyle = `${hydro}33`;
    context.fill();
    context.strokeStyle = hydro;
    context.lineWidth = 2;
    context.stroke();
  }
  if (result) {
    const radians = (result.azimuthDeg * Math.PI) / 180;
    context.strokeStyle = threat;
    context.lineWidth = 4;
    context.beginPath();
    context.moveTo(center, center);
    context.lineTo(center + Math.sin(radians) * radius, center - Math.cos(radians) * radius);
    context.stroke();
  }
  if (headingDeg !== null) {
    const radians = (headingDeg * Math.PI) / 180;
    context.strokeStyle = ink;
    context.lineWidth = 2;
    context.setLineDash([6, 6]);
    context.beginPath();
    context.moveTo(center, center);
    context.lineTo(center + Math.sin(radians) * (radius + 6), center - Math.cos(radians) * (radius + 6));
    context.stroke();
    context.setLineDash([]);
  }
}
