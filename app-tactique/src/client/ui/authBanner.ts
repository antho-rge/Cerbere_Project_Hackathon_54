import type { AppStore } from "../state/appState.ts";
import { AUTH_REFUSED_TEXT } from "../state/token.ts";
import { h } from "./dom.ts";

export function authBanner(store: AppStore): HTMLElement {
  const banner = h("p", { class: "bandeau-acces", role: "alert", hidden: true }, AUTH_REFUSED_TEXT);
  store.select(
    (state) => state.isAuthRefused,
    (isRefused) => (banner.hidden = !isRefused),
  );
  return banner;
}
