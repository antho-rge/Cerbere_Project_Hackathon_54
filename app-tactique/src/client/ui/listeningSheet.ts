import type { HeardEmitter, ObservationsResponse } from "../../shared/observations.ts";
import type { AppStore } from "../state/appState.ts";
import {
  countText,
  detailText,
  droneText,
  emitterTitle,
  emptyText,
  focusTarget,
  heardByText,
  LISTENING_FILTERS,
  LISTENING_POLL_MS,
  listeningPath,
  plural,
  radioText,
  summaryText,
  vendorText,
  type ListeningFilter,
} from "../state/listening.ts";
import { apiFetch, withToken } from "../state/token.ts";
import { h, markSegment, segmented } from "./dom.ts";
import { formatCoordinates, formatDistance, formatStamp } from "./format.ts";

export type ListeningActions = { showOnMap: (lat: number, lon: number) => void };

const SEARCH_DELAY_MS = 250;

function seenCell(emitter: HeardEmitter, nowT: number): HTMLElement {
  return h(
    "td",
    { class: "vu" },
    h("time", { class: "derniere", datetime: new Date(emitter.lastSeenT).toISOString() }, formatStamp(emitter.lastSeenT, nowT)),
    h("time", { class: "premiere", datetime: new Date(emitter.firstSeenT).toISOString() }, `depuis ${formatStamp(emitter.firstSeenT, nowT)}`),
  );
}

function emitterCell(emitter: HeardEmitter): HTMLElement {
  const drone = droneText(emitter);
  const vendor = vendorText(emitter);
  return h(
    "td",
    { class: "drone" },
    h("b", { class: emitter.name ? null : "masque" }, emitterTitle(emitter)),
    h("small", { class: "mono identifiant" }, h("span", {}, emitter.kind === "wifi" ? "MAC" : "BLE"), ` ${emitter.mac}`, emitter.isRandomMac ? h("em", { class: "aleatoire" }, " aléatoire") : null),
    vendor ? h("small", {}, vendor) : null,
    drone ? h("strong", { class: "pastille-suspect" }, drone) : null,
  );
}

function levelCell(emitter: HeardEmitter): HTMLElement {
  const fix = emitter.bestAt;
  return h(
    "td",
    { class: "niveau" },
    h("span", { class: "valeur" }, `${Math.round(emitter.bestRssiDb)} dB`),
    fix ? h("small", { class: "mono" }, `${formatCoordinates(fix.lat, fix.lon)}${fix.accM !== null ? ` ±${formatDistance(fix.accM)}` : ""}`) : h("small", {}, "position de l'agent inconnue"),
  );
}

function emitterRow(emitter: HeardEmitter, nowT: number, actions: ListeningActions): HTMLElement {
  const target = focusTarget(emitter);
  const row = h(
    "tr",
    {
      "data-drone": emitter.isDrone ? "oui" : "non",
      "data-localise": target ? "oui" : "non",
      tabindex: target ? 0 : null,
      title: target ? "Centrer la carte là où il a été entendu le plus fort" : null,
    },
    seenCell(emitter, nowT),
    emitterCell(emitter),
    h("td", { class: "radio" }, h("span", {}, radioText(emitter)), h("small", {}, detailText(emitter))),
    levelCell(emitter),
    h("td", { class: "ecoutes" }, countText(emitter)),
    h("td", { class: "sources" }, heardByText(emitter)),
  );
  if (!target) return row;
  const open = () => actions.showOnMap(target.lat, target.lon);
  row.addEventListener("click", open);
  row.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    open();
  });
  return row;
}

export function listeningSheet(store: AppStore, actions: ListeningActions): HTMLElement {
  let filter: ListeningFilter = "tout";
  let text = "";
  let timer: ReturnType<typeof setInterval> | null = null;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let isLoading = false;
  let total = 0;

  const count = h("p", { class: "registre-compte", role: "status" });
  const search = h("input", { type: "search", class: "filtre-texte", placeholder: "Nom, adresse, constructeur", "aria-label": "Chercher un émetteur" });
  const filters = segmented<ListeningFilter>("Afficher", LISTENING_FILTERS, filter, (value) => {
    filter = value;
    markSegment(filters, value);
    void refresh();
  });
  filters.classList.add("tri");
  const csvLink = h("a", { class: "lien-discret", download: "" }, "Télécharger en CSV");
  const journalLink = h("a", { class: "lien-discret", download: "" }, "Télécharger le journal brut");
  const body = h("tbody");
  const table = h(
    "table",
    { class: "registre ecoute" },
    h("thead", {}, h("tr", {}, h("th", {}, "Entendu"), h("th", {}, "Émetteur"), h("th", {}, "Radio"), h("th", {}, "Niveau max"), h("th", {}, "Écoutes"), h("th", {}, "Agents"))),
    body,
  );
  const empty = h("p", { class: "vide" }, "Chargement de l'écoute…");
  const shown = h("p", { class: "registre-compte ecoute-affiches" });
  const purge = purgeControl(async () => {
    const response = await apiFetch("/api/observations", { method: "DELETE" });
    if (!response.ok) return `Purge refusée (${response.status})`;
    const result = (await response.json()) as { emitters: number; files: number };
    await refresh();
    return `Purgé : ${plural(result.emitters, "émetteur")}, ${plural(result.files, "fichier")}`;
  }, () => total);

  const root = h(
    "section",
    { class: "registre-feuille ecoute-feuille", "aria-label": "Tout ce qui a été entendu" },
    h("header", { class: "registre-entete" }, h("h2", {}, "Écoute"), count, purge),
    h(
      "p",
      { class: "mention-tiers" },
      "Ces adresses appartiennent à des tiers (téléphones, montres, box du voisinage) : ce sont des données personnelles. Journal réservé au jeton, à purger après l'événement.",
    ),
    h("div", { class: "registre-filtres" }, search, filters, h("div", { class: "telechargements" }, csvLink, journalLink)),
    table,
    empty,
    shown,
  );

  const updateLinks = () => {
    csvLink.setAttribute("href", withToken(listeningPath("/api/observations.csv", filter, text, 5000)));
    journalLink.setAttribute("href", withToken("/api/observations/journal"));
  };

  const render = (data: ObservationsResponse) => {
    total = data.summary.total;
    const nowT = Date.now();
    count.textContent = summaryText(data.summary);
    table.hidden = data.emitters.length === 0;
    empty.hidden = data.emitters.length > 0;
    empty.textContent = emptyText(filter, text, total);
    shown.textContent = data.matching > data.emitters.length ? `${data.emitters.length} plus récents affichés sur ${data.matching}. Le CSV les contient tous.` : "";
    journalLink.hidden = data.summary.journal.bytes === 0;
    body.replaceChildren(...data.emitters.map((emitter) => emitterRow(emitter, nowT, actions)));
  };

  const refresh = async () => {
    updateLinks();
    if (isLoading) return;
    isLoading = true;
    try {
      const response = await apiFetch(listeningPath("/api/observations", filter, text));
      if (!response.ok) {
        table.hidden = true;
        empty.hidden = false;
        empty.textContent = response.status === 401 ? "Le serveur refuse la lecture : jeton absent ou faux." : `Le serveur ne fournit pas encore l'écoute (${response.status}).`;
        return;
      }
      render((await response.json()) as ObservationsResponse);
    } catch {
      empty.hidden = false;
      empty.textContent = "Serveur injoignable, nouvel essai dans quelques secondes.";
    } finally {
      isLoading = false;
    }
  };

  search.addEventListener("input", () => {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      text = search.value;
      void refresh();
    }, SEARCH_DELAY_MS);
  });

  store.select(
    (state) => state.navigation.sheet === "ecoute",
    (isOpen) => {
      if (isOpen && !timer) {
        void refresh();
        timer = setInterval(() => void refresh(), LISTENING_POLL_MS);
      }
      if (!isOpen && timer) {
        clearInterval(timer);
        timer = null;
      }
    },
  );
  updateLinks();
  return root;
}

function purgeControl(purge: () => Promise<string>, total: () => number): HTMLElement {
  const ask = h("button", { type: "button", class: "danger discret" }, "Purger");
  const confirm = h("button", { type: "button", class: "danger" }, "Confirmer");
  const cancel = h("button", { type: "button" }, "Annuler");
  const question = h("span", { class: "question" });
  const confirmRow = h("div", { class: "confirmation", role: "alertdialog", "aria-label": "Confirmer la purge", hidden: true }, question, confirm, cancel);
  const setAsking = (isAsking: boolean) => {
    ask.hidden = isAsking;
    confirmRow.hidden = !isAsking;
    if (!isAsking) return;
    question.textContent = `Oublier les ${plural(total(), "émetteur")} et effacer les fichiers du journal sur le serveur ?`;
    cancel.focus();
  };
  ask.addEventListener("click", () => setAsking(true));
  cancel.addEventListener("click", () => {
    setAsking(false);
    ask.focus();
  });
  confirm.addEventListener("click", async () => {
    setAsking(false);
    ask.disabled = true;
    ask.textContent = await purge().catch(() => "Liaison coupée, rien n'est purgé");
    setTimeout(() => {
      ask.textContent = "Purger";
      ask.disabled = false;
    }, 3000);
  });
  return h("div", { class: "vider" }, ask, confirmRow);
}
