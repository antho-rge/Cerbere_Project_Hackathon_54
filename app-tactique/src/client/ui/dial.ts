import { normalizeDeg, signedAngleDiffDeg } from "../../shared/geo.ts";

const SVG_NS = "http://www.w3.org/2000/svg";
const CARDINALS: Record<number, string> = { 0: "N", 90: "E", 180: "S", 270: "O" };

function svg(viewBox: string, className: string): SVGSVGElement {
  const element = document.createElementNS(SVG_NS, "svg");
  element.setAttribute("viewBox", viewBox);
  element.setAttribute("class", className);
  return element;
}

export type DialInput = { headingDeg: number | null; targetDeg: number | null; targetSpreadDeg: number; isPrecise: boolean };

export class CompassDial {
  readonly element: SVGSVGElement;
  private readonly rose: SVGGElement;
  private readonly target: SVGPathElement;
  private readonly targetTick: SVGPathElement;

  constructor() {
    this.element = svg("-110 -110 220 220", "cadran");
    this.element.setAttribute("role", "img");
    this.element.setAttribute("aria-label", "Cadran de direction : le haut est ta visée");
    const ticks: string[] = [];
    const labels: string[] = [];
    for (let angle = 0; angle < 360; angle += 10) {
      const isMajor = angle % 90 === 0;
      const inner = isMajor ? 86 : angle % 30 === 0 ? 91 : 94;
      const radians = (angle * Math.PI) / 180;
      ticks.push(`M${(Math.sin(radians) * inner).toFixed(2)} ${(-Math.cos(radians) * inner).toFixed(2)}L${(Math.sin(radians) * 97).toFixed(2)} ${(-Math.cos(radians) * 97).toFixed(2)}`);
      if (isMajor) {
        const text = CARDINALS[angle] ?? "";
        const x = Math.sin(radians) * 72;
        const y = -Math.cos(radians) * 72 + 4;
        labels.push(`<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" class="${angle % 90 === 0 ? "cardinal" : ""}" transform="rotate(${angle} ${x.toFixed(1)} ${(y - 4).toFixed(1)})">${text}</text>`);
      }
    }
    this.element.innerHTML = `
      <circle class="cadran-fond" r="104" />
      <g class="cadran-rose"><path class="cadran-graduations" d="${ticks.join("")}" />${labels.join("")}
        <path class="cadran-cible" d="" /><path class="cadran-cible-trait" d="" /></g>
      <path class="cadran-repere" d="M0 -108L7 -94H-7Z" />
      <path class="cadran-axe" d="M0 -60V-30M0 30V60M-60 0H-30M30 0H60" />`;
    this.rose = this.element.querySelector(".cadran-rose")!;
    this.target = this.element.querySelector(".cadran-cible")!;
    this.targetTick = this.element.querySelector(".cadran-cible-trait")!;
  }

  update(input: DialInput): void {
    const heading = input.headingDeg ?? 0;
    this.rose.setAttribute("transform", `rotate(${-heading})`);
    this.element.classList.toggle("sans-cap", input.headingDeg === null);
    if (input.targetDeg === null) {
      this.target.setAttribute("d", "");
      this.targetTick.setAttribute("d", "");
      return;
    }
    const spread = Math.max(4, Math.min(80, input.targetSpreadDeg));
    this.target.setAttribute("d", arcPath(input.targetDeg - spread, input.targetDeg + spread, 98, 108));
    const radians = (input.targetDeg * Math.PI) / 180;
    this.targetTick.setAttribute("d", `M${Math.sin(radians) * 20} ${-Math.cos(radians) * 20}L${Math.sin(radians) * 96} ${-Math.cos(radians) * 96}`);
    this.element.classList.toggle("cible-floue", !input.isPrecise);
  }
}

function arcPath(fromDeg: number, toDeg: number, inner: number, outer: number): string {
  const point = (angle: number, radius: number) => {
    const radians = (angle * Math.PI) / 180;
    return `${(Math.sin(radians) * radius).toFixed(2)} ${(-Math.cos(radians) * radius).toFixed(2)}`;
  };
  const isLarge = toDeg - fromDeg > 180 ? 1 : 0;
  return `M${point(fromDeg, outer)}A${outer} ${outer} 0 ${isLarge} 1 ${point(toDeg, outer)}L${point(toDeg, inner)}A${inner} ${inner} 0 ${isLarge} 0 ${point(fromDeg, inner)}Z`;
}

export class HeadingTape {
  readonly element: SVGSVGElement;
  private readonly scale: SVGGElement;
  private readonly marker: SVGGElement;
  private readonly readout: SVGTextElement;
  private readonly halfSpanDeg = 60;

  constructor() {
    this.element = svg("-200 0 400 64", "bande-cap");
    this.element.setAttribute("role", "img");
    this.element.setAttribute("aria-label", "Bande de cap");
    this.element.setAttribute("preserveAspectRatio", "xMidYMid meet");
    this.element.innerHTML = `<rect class="bande-fond" x="-200" y="0" width="400" height="64" />
      <g class="bande-graduations"></g>
      <g class="bande-cible"><path d="M0 40l9 14H-9Z" /><path d="M0 0V40" /></g>
      <path class="bande-repere" d="M-9 26L0 36L9 26Z" />
      <rect class="bande-lecture-fond" x="-34" y="0" width="68" height="26" />
      <text class="bande-lecture" x="0" y="20">---</text>`;
    this.scale = this.element.querySelector(".bande-graduations")!;
    this.marker = this.element.querySelector(".bande-cible")!;
    this.readout = this.element.querySelector(".bande-lecture")!;
  }

  update(headingDeg: number | null, targetDeg: number | null): void {
    const heading = headingDeg ?? 0;
    const pixelsPerDeg = 200 / this.halfSpanDeg;
    const parts: string[] = [];
    const start = Math.floor((heading - this.halfSpanDeg) / 5) * 5;
    for (let angle = start; angle <= heading + this.halfSpanDeg; angle += 5) {
      const x = (angle - heading) * pixelsPerDeg;
      const normalized = normalizeDeg(angle);
      const isLabel = normalized % 15 === 0;
      parts.push(`<path d="M${x.toFixed(1)} 64V${isLabel ? 46 : 54}" />`);
      if (isLabel) {
        const text = CARDINALS[normalized] ?? String(normalized).padStart(3, "0");
        parts.push(`<text x="${x.toFixed(1)}" y="40" class="${CARDINALS[normalized] ? "cardinal" : ""}">${text}</text>`);
      }
    }
    this.scale.innerHTML = parts.join("");
    this.readout.textContent = headingDeg === null ? "---" : String(Math.round(normalizeDeg(heading))).padStart(3, "0");
    if (targetDeg === null) {
      this.marker.setAttribute("visibility", "hidden");
      return;
    }
    const diff = signedAngleDiffDeg(targetDeg, heading);
    const clamped = Math.max(-this.halfSpanDeg + 3, Math.min(this.halfSpanDeg - 3, diff));
    this.marker.setAttribute("visibility", "visible");
    this.marker.setAttribute("transform", `translate(${(clamped * pixelsPerDeg).toFixed(1)} 0)`);
    this.marker.classList.toggle("hors-champ", Math.abs(diff) > this.halfSpanDeg - 3);
  }
}
