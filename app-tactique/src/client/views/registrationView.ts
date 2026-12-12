import type { AgentClass } from "../../shared/protocol.ts";
import { buildRegistration, isPcChoice, saveRegistration, type AgentChoice, type Registration } from "../state/registration.ts";
import { h } from "../ui/dom.ts";
import { pairingSheet } from "../ui/pairingSheet.ts";
import { classSymbol } from "../ui/symbols.ts";

type ChoiceCard = { choice: Exclude<AgentChoice, "pose">; agentClass: AgentClass; title: string; detail: string };

const CARDS: readonly ChoiceCard[] = [
  {
    choice: "phone-wifi",
    agentClass: "phone-wifi",
    title: "Téléphone seul (Wi-Fi et Bluetooth)",
    detail: "Capte le Remote ID et les points d'accès de drones avec ses puces internes. Donne sa position et son cap.",
  },
  {
    choice: "pc-wifi",
    agentClass: "pc-wifi",
    title: "PC avec carte Wi-Fi",
    detail: "Carte interne ou Alfa en mode moniteur. Le PC lance le nœud, un téléphone donne la position.",
  },
  {
    choice: "sdr-wide",
    agentClass: "sdr-wide",
    title: "PC avec HackRF ou RSA306B",
    detail: "Voit le spectre 2,4 et 5,8 GHz et mesure les relèvements. Le PC lance le nœud, un téléphone donne la position.",
  },
  {
    choice: "ui",
    agentClass: "ui",
    title: "Écran de carte",
    detail: "Affiche la situation pour le poste de commandement. Ne capte rien.",
  },
];

export type RegistrationContext = {
  selfNodeId: string;
  isPhoneScreen: boolean;
  name: string;
  publicUrl: string | null;
  current: Registration | null;
};

export function registrationSheet(context: RegistrationContext, onDone: (registration: Registration) => void): HTMLElement {
  const body = h("div", { class: "inscription-corps" });
  const root = h(
    "section",
    { class: "inscription", "aria-labelledby": "inscription-titre" },
    h("header", { class: "inscription-tete" }, h("h1", { id: "inscription-titre" }, "Cet appareil sur le terrain"), h("p", {}, "Choisis ce qu'il est. Le choix reste gardé sur l'appareil.")),
    body,
  );

  const showChoices = () => {
    const list = h(
      "ul",
      { class: "inscription-choix", role: "list" },
      ...CARDS.map((card) =>
        h(
          "li",
          {},
          h(
            "button",
            {
              type: "button",
              class: "choix-agent",
              "aria-pressed": context.current?.choice === card.choice ? "true" : "false",
              onclick: () => pick(card.choice),
            },
            classSymbol(card.agentClass, card.choice === "phone-wifi" ? "phone" : "sdr", false),
            h("span", { class: "choix-texte" }, h("b", {}, card.title), h("small", {}, card.detail)),
          ),
        ),
      ),
    );
    body.replaceChildren(list);
  };

  const pick = (choice: AgentChoice) => {
    const registration = buildRegistration(choice, context.selfNodeId, context.isPhoneScreen, context.current);
    saveRegistration(registration);
    if (!isPcChoice(registration.choice) || !registration.pcNodeId || !registration.phoneNodeId) {
      onDone(registration);
      return;
    }
    const suffix = registration.choice === "pc-wifi" ? "Wi-Fi" : "SDR";
    body.replaceChildren(
      h("h2", { class: "inscription-sous-titre" }, registration.choice === "pc-wifi" ? "Brancher le PC avec carte Wi-Fi" : "Brancher le PC avec HackRF ou RSA306B"),
      pairingSheet({
        agentClass: registration.choice,
        pcNodeId: registration.pcNodeId,
        phoneNodeId: registration.phoneNodeId,
        name: `${context.name} ${suffix}`,
        isThisPhone: context.isPhoneScreen,
        publicUrl: context.publicUrl,
      }),
      h(
        "div",
        { class: "rangee inscription-fin" },
        h("button", { type: "button", onclick: showChoices }, "Changer de type"),
        h("button", { type: "button", class: "principal", onclick: () => onDone(registration) }, context.isPhoneScreen ? "Ouvrir la vue terrain" : "Ouvrir la carte"),
      ),
    );
  };

  showChoices();
  return root;
}
