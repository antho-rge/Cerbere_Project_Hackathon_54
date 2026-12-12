import QRCode from "qrcode";
import type { AppStore } from "../state/appState.ts";
import { h } from "./dom.ts";
import { serverBaseUrl } from "./serverAddress.ts";
import { withToken } from "../state/token.ts";

async function resolveUrl(store: AppStore): Promise<string> {
  return withOperatorView(await serverBaseUrl(store.get().publicUrl));
}

function withOperatorView(base: string): string {
  const url = new URL(base);
  url.searchParams.set("vue", "operateur");
  return withToken(url.toString());
}

export function qrButton(store: AppStore): HTMLElement {
  const dialog = h("dialog", { class: "feuille-dialogue qr-dialogue", "aria-label": "Rejoindre depuis un téléphone" });
  const figure = h("div", { class: "qr-image" });
  const link = h("a", { class: "qr-lien mono", target: "_blank", rel: "noopener" });
  const note = h("p", { class: "aide" });
  dialog.append(
    h("h2", {}, "Rejoindre depuis un téléphone"),
    figure,
    link,
    note,
    h("form", { method: "dialog" }, h("button", { type: "submit" }, "Fermer")),
  );
  const open = async () => {
    const url = await resolveUrl(store);
    link.textContent = url;
    link.href = url;
    const isSecure = url.startsWith("https://") || url.includes("//localhost");
    note.textContent = isSecure
      ? "Scanne avec l'appareil photo. Le GPS et la boussole demandent cette adresse sécurisée."
      : "Adresse non sécurisée : le GPS et la boussole seront refusés. Lance bun run tunnel ou bun run usb.";
    const color = getComputedStyle(document.documentElement).getPropertyValue("--encre").trim() || "#1d2a1f";
    figure.innerHTML = await QRCode.toString(url, { type: "svg", margin: 1, errorCorrectionLevel: "M", color: { dark: color, light: "#0000" } });
    if (!dialog.open) dialog.showModal();
  };
  document.body.append(dialog);
  return h("button", { type: "button", class: "bouton-qr", onclick: () => void open() }, "QR");
}
