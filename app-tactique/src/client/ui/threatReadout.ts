import { missingPositionText } from "../map/reportsModel.ts";
import { isUnresolved, trackTitle } from "../map/trackPrecision.ts";
import { primaryTrack, selectedDrone, type AppStore } from "../state/appState.ts";
import { h, setText } from "./dom.ts";
import { formatDistance } from "./format.ts";

export function threatReadout(store: AppStore, onLaunchTask: () => void): HTMLElement {
  const title = h("b");
  const detail = h("span", { class: "lecture-detail" });
  const suspect = h("strong", { class: "lecture-suspect", hidden: true });
  const launch = h("button", { type: "button", class: "lecture-tache", hidden: true }, "Lancer une tâche sur ce drone");
  launch.addEventListener("click", onLaunchTask);
  const root = h("div", { class: "lecture-menace", role: "status" }, h("span", { class: "lecture-etiquette" }, "Menace"), title, detail, suspect, launch);
  const tracksText = (count: number) => `${count} piste${count > 1 ? "s" : ""}`;
  store.subscribe((state, previous) => {
    if (state.server === previous.server && state.selectedDroneId === previous.selectedDroneId && state.selectedTrackId === previous.selectedTrackId) return;
    const drone = selectedDrone(state);
    const track = primaryTrack(state);
    root.dataset.actif = track || drone ? "oui" : "non";
    setText(title, drone ? drone.name || drone.droneId : track ? trackTitle(track) : "Aucune");
    const count = (state.server?.tracks ?? []).filter((item) => item.status !== "lost").length;
    const names = new Map((state.server?.nodes ?? []).map((node) => [node.nodeId, node.name]));
    const missing = track ? missingPositionText(track, (nodeId) => names.get(nodeId) ?? nodeId) : null;
    const position = track?.estimate ? (isUnresolved(track) ? "position non résolue" : `CEP50 ${formatDistance(track.estimate.cep50M)}  CEP90 ${formatDistance(track.estimate.cep90M)}`) : (missing ?? "");
    setText(detail, drone ? `drone ${drone.droneId}, ${drone.status}, ${tracksText(count)}` : track ? `${position}, ${tracksText(count)}` : "Bandes surveillées : 2,4 et 5,8 GHz, Remote ID");
    launch.hidden = !track && !drone;
    const suspects = (state.server?.announced ?? []).filter((item) => item.isSuspect);
    suspect.hidden = suspects.length === 0;
    setText(suspect, suspects.length === 1 ? `Annonce suspecte : ${suspects[0]!.uasId}` : `${suspects.length} annonces suspectes`);
  });
  return root;
}
