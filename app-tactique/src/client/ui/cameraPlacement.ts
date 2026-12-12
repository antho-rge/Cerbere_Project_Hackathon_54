import type { AppStore } from "../state/appState.ts";
import { h, setText } from "./dom.ts";

export function cameraPlacementNotice(store: AppStore): HTMLElement {
  const text = h("span", {});
  const cancel = h("button", { type: "button" }, "Annuler");
  cancel.addEventListener("click", () => store.set({ cameraPlacement: null }));
  const root = h("p", { class: "camera-placement", role: "status", hidden: true }, text, cancel);
  store.select(
    (state) => state.cameraPlacement,
    (placement) => {
      root.hidden = placement === null;
      if (placement) setText(text, `Touche la carte à l'endroit de « ${placement.name} »`);
    },
  );
  return root;
}
