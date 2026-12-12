import { STATUS_TEXT, type CatalogueEntry, type CatalogueLoad, type CatalogueWeakness } from "../state/catalogue.ts";
import { h } from "./dom.ts";

function sourceLink(url: string | undefined): HTMLElement | null {
  if (!url) return null;
  let host = url;
  try {
    host = new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return h("span", { class: "mono" }, url);
  }
  return h("a", { href: url, target: "_blank", rel: "noopener noreferrer", class: "source" }, host);
}

function weaknessItem(weakness: CatalogueWeakness): HTMLElement {
  const meta = [weakness.versions, weakness.annee ? String(weakness.annee) : null, weakness.corrige ? `corrigé : ${weakness.corrige}` : null, weakness.verification].filter(Boolean).join(", ");
  return h(
    "li",
    {},
    h("b", {}, weakness.titre),
    weakness.resume ? h("p", {}, weakness.resume) : null,
    weakness.consequence ? h("p", { class: "consequence" }, weakness.consequence) : null,
    h("p", { class: "aide" }, meta, meta && weakness.source ? "  " : "", sourceLink(weakness.source)),
  );
}

function entrySection(entry: CatalogueEntry): HTMLElement {
  const status = entry.statut?.etat ? STATUS_TEXT[entry.statut.etat] ?? entry.statut.etat : "inconnu";
  const decodable = entry.decodable ?? [];
  const weaknesses = entry.faiblesses ?? [];
  return h(
    "section",
    { class: "catalogue", "data-statut": entry.statut?.etat ?? "inconnu" },
    h("h3", {}, "Fiche du protocole"),
    h("p", { class: "catalogue-nom" }, h("b", {}, entry.nom), h("span", { class: "statut-protocole" }, status)),
    entry.statut?.description ? h("p", { class: "aide" }, entry.statut.description) : null,
    entry.modeles?.length ? h("p", { class: "aide" }, `Modèles : ${entry.modeles.join(", ")}`) : null,
    h("h4", {}, "Ce qui se décode"),
    decodable.length > 0
      ? h(
          "ul",
          { class: "decodable" },
          ...decodable.map((item) => h("li", {}, item.quoi, item.outil ? h("small", {}, ` avec ${item.outil}`) : null, item.verification ? h("small", { class: "aide" }, ` (${item.verification})`) : null, " ", sourceLink(item.url))),
        )
      : h("p", { class: "aide" }, "Rien de décodable connu en clair."),
    entry.chiffrement ? h("p", { class: "aide" }, `Chiffrement : ${entry.chiffrement}`) : null,
    h("h4", {}, `Faiblesses publiques (${weaknesses.length})`),
    weaknesses.length > 0 ? h("ol", { class: "faiblesses-liste" }, ...weaknesses.map(weaknessItem)) : h("p", { class: "aide" }, "Aucune faiblesse publique recensée."),
  );
}

export function catalogueSection(protocolId: string | null, load: CatalogueLoad): HTMLElement {
  if (!protocolId) return h("section", { class: "catalogue" }, h("h3", {}, "Fiche du protocole"), h("p", { class: "aide" }, "Protocole non identifié : pas de fiche à montrer."));
  if (load.state === "indisponible") {
    return h(
      "section",
      { class: "catalogue indisponible" },
      h("h3", {}, "Fiche du protocole"),
      h("p", {}, `Catalogue indisponible (${load.reason}). Le protocole noté est `, h("span", { class: "mono" }, protocolId), ". Le reste de la fiche est à jour."),
    );
  }
  if (load.state === "chargement") return h("p", { class: "aide" }, "Lecture du catalogue…");
  const entry = load.entries.get(protocolId);
  if (!entry) return h("section", { class: "catalogue" }, h("h3", {}, "Fiche du protocole"), h("p", { class: "aide" }, `Pas de fiche « ${protocolId} » dans le catalogue.`));
  return entrySection(entry);
}
