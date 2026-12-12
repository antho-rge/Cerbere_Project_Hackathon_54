import type { DroneCategory } from "../state/droneImages.ts";

const SVG_NS = "http://www.w3.org/2000/svg";

const rotor = (x: number, y: number, r: number) => `<circle cx="${x}" cy="${y}" r="${r}" />`;

const DRAWINGS: Record<DroneCategory, string> = {
  pliable: [
    '<path d="M27 16h10l2 4v8l-2 4H27l-2-4v-8z" />',
    '<path d="M27 18L15 9M37 18l12-9M27 30L15 39M37 30l12 9" />',
    rotor(13, 8, 7),
    rotor(51, 8, 7),
    rotor(13, 40, 7),
    rotor(51, 40, 7),
    '<path class="plein" d="M30 32h4v3h-4z" />',
  ].join(""),
  fpv: [
    '<path d="M28 19h8v10h-8z" />',
    '<path d="M28 19L16 9M36 19l12-10M28 29L16 39M36 29l12 10" />',
    rotor(14, 8, 8.5),
    rotor(50, 8, 8.5),
    rotor(14, 40, 8.5),
    rotor(50, 40, 8.5),
    '<path class="plein" d="M30 15h4v4h-4z" />',
  ].join(""),
  professionnel: [
    '<path d="M25 17h14v14H25z" />',
    '<path d="M25 20H9M39 20h16M25 28H9M39 28h16M9 20v8M55 20v8" />',
    rotor(7, 12, 6.5),
    rotor(57, 12, 6.5),
    rotor(7, 36, 6.5),
    rotor(57, 36, 6.5),
    '<circle class="plein" cx="32" cy="24" r="2.5" />',
  ].join(""),
  "aile-fixe": ['<path d="M32 8l26 22-6 4-20-10-20 10-6-4z" />', '<path d="M32 8v28M28 36h8" />'].join(""),
  "grand-public": [
    '<path d="M28 18h8v12h-8z" />',
    '<path d="M28 20L18 12M36 20l10-8M28 28L18 36M36 28l10 8" />',
    rotor(15, 10, 7),
    rotor(49, 10, 7),
    rotor(15, 38, 7),
    rotor(49, 38, 7),
    '<circle cx="15" cy="10" r="9.5" class="garde" /><circle cx="49" cy="10" r="9.5" class="garde" /><circle cx="15" cy="38" r="9.5" class="garde" /><circle cx="49" cy="38" r="9.5" class="garde" />',
  ].join(""),
  inconnu: [
    '<path d="M32 12l12 12-12 12-12-12z" />',
    '<path d="M29.5 21.5a2.6 2.6 0 1 1 3.6 2.4c-.8.4-1.1.9-1.1 1.7M32 28.4v.4" />',
    '<path class="tirets" d="M12 6l10 8M52 6l-10 8M12 42l10-8M52 42l-10-8" />',
  ].join(""),
};

export function silhouette(category: DroneCategory, label: string): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 64 48");
  svg.setAttribute("class", "silhouette");
  svg.setAttribute("data-categorie", category);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", label);
  svg.innerHTML = DRAWINGS[category];
  return svg;
}
