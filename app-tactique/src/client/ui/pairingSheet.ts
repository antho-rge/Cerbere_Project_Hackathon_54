import QRCode from "qrcode";
import { commandsFor, isLocalOnly, pairingPhoneUrl, type AgentCommand, type PcClass } from "../state/agentCommands.ts";
import { h } from "./dom.ts";
import { serverBaseUrl } from "./serverAddress.ts";
import { token } from "../state/token.ts";

export type PairingInput = {
  agentClass: PcClass;
  pcNodeId: string;
  phoneNodeId: string;
  name: string;
  isThisPhone: boolean;
  publicUrl: string | null;
};

function commandBlock(command: AgentCommand): HTMLElement {
  const text = [`cd ${command.directory}`, ...command.lines].join("\n");
  const copy = h("button", { type: "button", class: "copier" }, "Copier");
  copy.addEventListener("click", () => {
    void navigator.clipboard?.writeText(text).then(
      () => (copy.textContent = "Copié"),
      () => (copy.textContent = "Copie refusée, sélectionne le texte"),
    );
  });
  return h(
    "figure",
    { class: "commande" },
    h("figcaption", {}, h("b", {}, command.title), copy),
    h("pre", { class: "mono", tabindex: 0 }, text),
    h("p", { class: "aide" }, command.note),
  );
}

export function pairingSheet(input: PairingInput): HTMLElement {
  const commands = h("div", { class: "commandes" }, h("p", { class: "aide" }, "Lecture de l'adresse du serveur…"));
  const qr = h("div", { class: "qr-image" });
  const link = h("a", { class: "qr-lien mono", target: "_blank", rel: "noopener" });
  const warning = h("p", { class: "avertissement", hidden: true });
  const phoneText = input.isThisPhone
    ? "Ce téléphone donne déjà position et cap au PC. Garde-le sur toi, posé contre le PC ou l'antenne."
    : "Scanne ce QR avec le téléphone qui restera avec le PC : il donnera la position et le cap du nœud.";
  const root = h(
    "div",
    { class: "appairage" },
    h(
      "section",
      { class: "appairage-etape" },
      h("h3", {}, "Sur le PC, dans un terminal"),
      h("p", { class: "identifiants mono" }, `nœud ${input.pcNodeId}  apparié à ${input.phoneNodeId}`),
      commands,
      warning,
    ),
    h("section", { class: "appairage-etape" }, h("h3", {}, "Téléphone de position"), h("p", {}, phoneText), qr, link),
  );
  void serverBaseUrl(input.publicUrl).then(async (serverUrl) => {
    const target = { agentClass: input.agentClass, serverUrl, pcNodeId: input.pcNodeId, phoneNodeId: input.phoneNodeId, name: input.name, token: token() };
    commands.replaceChildren(...commandsFor(target).map(commandBlock));
    if (isLocalOnly(serverUrl)) {
      warning.hidden = false;
      warning.textContent = "Adresse locale : un autre PC ne la joindra pas. Lance le serveur avec bun run lan ou bun run tunnel, puis rouvre cet écran.";
    }
    const phoneUrl = pairingPhoneUrl(serverUrl, input.phoneNodeId, input.name, token());
    link.textContent = phoneUrl;
    link.href = phoneUrl;
    const color = getComputedStyle(document.documentElement).getPropertyValue("--encre").trim() || "#1d2a1f";
    qr.innerHTML = await QRCode.toString(phoneUrl, { type: "svg", margin: 1, errorCorrectionLevel: "M", color: { dark: color, light: "#0000" } });
  });
  return root;
}
