import type { AgentClass, NodeKind } from "../../shared/protocol.ts";

const SVG_NS = "http://www.w3.org/2000/svg";

function glyphFor(kind: NodeKind): string {
  switch (kind) {
    case "phone":
      return '<path d="M15 9v14M11 9l4 5 4-5" />';
    case "sdr":
      return '<path d="M15 23V12M10 9l5 5 5-5M8 18h4M18 18h4" />';
    case "central":
      return '<path d="M15 23V10M9 8l6 6 6-6M7 21h16" /><circle cx="15" cy="10" r="1.5" />';
    case "sim":
      return '<path d="M15 23V12M10 9l5 5 5-5" />';
    case "ui":
      return '<path d="M9 11h12v8H9z" />';
  }
}

export function agentSymbol(kind: NodeKind, isSimulated: boolean): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 30 30");
  svg.setAttribute("class", "symbole-agent");
  svg.setAttribute("aria-hidden", "true");
  const dash = isSimulated ? ' stroke-dasharray="3 2"' : "";
  const frame = kind === "central" ? '<rect x="2" y="4" width="26" height="22" /><rect x="5" y="7" width="20" height="16" />' : `<rect x="2" y="5" width="26" height="20"${dash} />`;
  svg.innerHTML = `<g class="cadre">${frame}</g><g class="glyphe">${glyphFor(kind)}</g>`;
  return svg;
}

const WIFI_GLYPH = '<path d="M11.5 18.2a5 5 0 0 1 7 0M8.6 15.2a9.2 9.2 0 0 1 12.8 0" /><circle class="plein" cx="15" cy="21.3" r="1.5" />';
const SPECTRUM_GLYPH = '<path d="M5 20h4.5l2.2-7.5 2.6 9.5 2.6-9.5 2.2 7.5H25" />';
const FIXED_BAND = '<rect class="bande" x="2" y="5" width="26" height="3.6" />';

function classParts(agentClass: AgentClass | null, kind: NodeKind): { band: string; glyph: string } {
  switch (agentClass) {
    case "phone-wifi":
      return { band: "", glyph: WIFI_GLYPH };
    case "pc-wifi":
      return { band: FIXED_BAND, glyph: WIFI_GLYPH };
    case "sdr-wide":
      return { band: FIXED_BAND, glyph: SPECTRUM_GLYPH };
    case "sdr-narrow":
      return { band: "", glyph: glyphFor("sdr") };
    case "ui":
      return { band: "", glyph: glyphFor("ui") };
    case null:
      return { band: "", glyph: glyphFor(kind) };
  }
}

export function classSymbol(agentClass: AgentClass | null, kind: NodeKind, isSimulated: boolean): SVGSVGElement {
  if (kind === "central" && agentClass !== "sdr-wide") return agentSymbol(kind, isSimulated);
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 30 30");
  svg.setAttribute("class", "symbole-agent");
  svg.setAttribute("aria-hidden", "true");
  svg.dataset.classe = agentClass ?? "aucune";
  const dash = isSimulated ? ' stroke-dasharray="3 2"' : "";
  const { band, glyph } = classParts(agentClass, kind);
  svg.innerHTML = `<g class="cadre"><rect x="2" y="5" width="26" height="20"${dash} />${band}</g><g class="glyphe">${glyph}</g>`;
  return svg;
}

export function announcedDroneSymbol(): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 30 30");
  svg.setAttribute("class", "symbole-annonce");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = '<circle class="anneau" cx="15" cy="15" r="11.5" /><path class="glyphe" d="M10 10l10 10M20 10 10 20" /><circle class="moyeu" cx="15" cy="15" r="2.2" />';
  return svg;
}

export function announcedPilotSymbol(): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 22 22");
  svg.setAttribute("class", "symbole-pilote");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = '<rect x="3" y="3" width="16" height="16" /><path d="M8 15V7h4a2.5 2.5 0 0 1 0 5H8" />';
  return svg;
}

export type ThreatPrecision = "precise" | "zone" | "non-resolue";

export function threatSymbol(precision: ThreatPrecision): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 34 34");
  svg.setAttribute("class", precision === "precise" ? "symbole-menace" : `symbole-menace flou ${precision}`);
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML =
    precision === "precise"
      ? '<path class="cadre" d="M17 2 32 17 17 32 2 17Z" /><path class="glyphe" d="M10 17h14M17 10v4M12 13l5-3 5 3" />'
      : precision === "zone"
        ? '<path class="cadre" d="M17 2 32 17 17 32 2 17Z" stroke-dasharray="4 3" /><text x="17" y="22" text-anchor="middle">?</text>'
        : '<path class="cadre" d="M17 2 32 17 17 32 2 17Z" stroke-dasharray="1.5 3" /><path class="barre" d="M8 26 26 8" /><text x="17" y="22" text-anchor="middle">?</text>';
  return svg;
}

export function emitterSymbol(kind: "drone" | "pilot"): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 26 26");
  svg.setAttribute("class", "symbole-verite");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML =
    kind === "drone"
      ? '<path d="M13 3v20M3 13h20" /><circle cx="13" cy="13" r="6" />'
      : '<path d="M13 3v20M3 13h20" /><rect x="7" y="7" width="12" height="12" />';
  return svg;
}
