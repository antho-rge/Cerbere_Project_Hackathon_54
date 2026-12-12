import type { AppStore } from "../state/appState.ts";
import { CLASS_LABELS } from "../state/agentClasses.ts";
import type { Registration } from "../state/registration.ts";
import { registrationSheet } from "../views/registrationView.ts";
import { h } from "./dom.ts";

const SHORT_LABELS: Record<Registration["choice"], string> = {
  "phone-wifi": "Téléphone seul",
  "pc-wifi": "PC Wi-Fi",
  "sdr-wide": "PC SDR",
  ui: "Écran",
  pose: "Position d'un PC",
};

function reloadWithoutChoice(): void {
  const url = new URL(location.href);
  url.searchParams.delete("agent");
  url.searchParams.delete("vue");
  location.assign(url.toString());
}

export function agentButton(store: AppStore, registration: Registration): HTMLElement {
  const dialog = h("dialog", { class: "feuille-dialogue dialogue-agent", "aria-label": "Type d'agent de cet appareil" });
  document.body.append(dialog);
  const open = () => {
    const state = store.get();
    const sheet = registrationSheet(
      {
        selfNodeId: state.selfNodeId,
        isPhoneScreen: state.settings.view === "operateur",
        name: state.settings.name,
        publicUrl: state.publicUrl,
        current: registration,
      },
      (chosen) => {
        if (chosen.choice === registration.choice) {
          dialog.close();
          return;
        }
        reloadWithoutChoice();
      },
    );
    dialog.replaceChildren(sheet, h("form", { method: "dialog" }, h("button", { type: "submit" }, "Fermer")));
    if (!dialog.open) dialog.showModal();
  };
  const label = registration.choice === "pose" ? SHORT_LABELS.pose : SHORT_LABELS[registration.choice];
  return h(
    "button",
    { type: "button", class: "bouton-agent", title: registration.choice === "pose" ? "Téléphone de position" : CLASS_LABELS[registration.choice], onclick: open },
    h("span", { class: "visuel-cache" }, "Agent : "),
    label,
  );
}
