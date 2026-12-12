import {
  CATEGORY_TEXT,
  droneCategory,
  droneManifest,
  findDroneImage,
  imageUrl,
  loadDroneManifest,
  isExactModel,
  normalizeName,
  type CategoryHints,
  type DroneImage,
} from "../state/droneImages.ts";
import { h } from "./dom.ts";
import { silhouette } from "./silhouettes.ts";

export type VisualSize = "vignette" | "fiche";

function credit(image: DroneImage): HTMLElement {
  const license = image.licenseUrl ? h("a", { href: image.licenseUrl, target: "_blank", rel: "noopener noreferrer" }, image.license) : image.license;
  return h(
    "small",
    { class: "credit" },
    `Photo ${image.author}, `,
    license,
    ", ",
    h("a", { href: image.source, target: "_blank", rel: "noopener noreferrer" }, "Wikimedia Commons"),
  );
}

function photoCaption(image: DroneImage, hints: CategoryHints): HTMLElement {
  const name = `${image.vendor} ${image.model}`;
  const isLiteral = normalizeName(hints.model ?? "").endsWith(normalizeName(image.model));
  const lead = isLiteral ? name : isExactModel(image, hints) ? `${name}, modèle annoncé « ${hints.model} »` : `${name}, proche du modèle annoncé « ${hints.model} »`;
  return h("figcaption", {}, h("span", {}, lead), credit(image));
}

function fallbackCaption(hints: CategoryHints, category: ReturnType<typeof droneCategory>): HTMLElement {
  const known = [hints.vendor, hints.model].filter(Boolean).join(" ");
  const kind = CATEGORY_TEXT[category];
  const text = known ? `${known} : pas de photo, silhouette de ${kind}` : category === "inconnu" ? "Modèle inconnu" : `Modèle inconnu, silhouette de ${kind} déduite du signal`;
  return h("figcaption", {}, h("span", {}, text));
}

function fill(figure: HTMLElement, hints: CategoryHints, size: VisualSize): void {
  const image = findDroneImage(droneManifest(), hints);
  const category = droneCategory(hints, image);
  figure.dataset.categorie = category;
  figure.dataset.photo = image ? "oui" : "non";
  const label = image ? `${image.vendor} ${image.model}` : CATEGORY_TEXT[category];
  const visual = image ? h("img", { src: imageUrl(image), alt: label, loading: "lazy", decoding: "async", width: size === "fiche" ? 560 : 96 }) : silhouette(category, label);
  if (size === "vignette") {
    figure.title = image ? `${label}, photo ${image.author}, ${image.license}` : label;
    figure.replaceChildren(visual);
    return;
  }
  figure.replaceChildren(visual, image ? photoCaption(image, hints) : fallbackCaption(hints, category));
}

export function droneVisual(hints: CategoryHints, size: VisualSize): HTMLElement {
  const figure = h("figure", { class: `visuel-drone visuel-${size}` });
  fill(figure, hints, size);
  if (!droneManifest()) void loadDroneManifest().then((manifest) => manifest && fill(figure, hints, size));
  return figure;
}

export function visualKey(hints: CategoryHints): string {
  return [hints.vendor ?? "", hints.model ?? "", hints.signature ?? "", hints.protocolId ?? "", droneManifest() ? 1 : 0].join("|");
}
