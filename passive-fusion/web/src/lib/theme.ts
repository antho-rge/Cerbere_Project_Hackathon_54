// Canvas colours. Kept in sync with the CSS custom properties in styles.css (:root).
export const C = {
  bg: "#070a07",
  panel: "#0c110c",
  grid: "#1b261b",
  gridStrong: "#2a3a29",
  text: "#c9d6bf",
  dim: "#647460",
  phosphor: "#5cff8a",
  amber: "#ffb52e",
  red: "#ff3d3d",
  cyan: "#38d9ff",
  violet: "#c59bff",
  hatchBg: "#0f150f",
  hatchFg: "#1f2b1e",
};

export const FONT_MONO = '"JetBrains Mono", ui-monospace, monospace';

// Waterfall ramps (low -> high). "phosphore" is the default: black -> deep green -> phosphor -> amber -> white.
export const WF_PALETTES: Record<string, { label: string; stops: string[] }> = {
  phosphor: { label: "Phosphore", stops: ["#020502", "#06260f", "#0f6b2c", "#3fdc6a", "#d8ff6a", "#fff6c8"] },
  thermal: { label: "Thermique", stops: ["#0b0d2b", "#2a0f5e", "#7a1f6e", "#c4363d", "#f08a24", "#fff5a0"] },
  turbo: { label: "Turbo", stops: ["#30123b", "#4145ab", "#28bbec", "#a2fc3c", "#fb8022", "#7a0403"] },
  gray: { label: "Gris", stops: ["#050605", "#2b302b", "#6d756b", "#b9c2b5", "#ffffff"] },
};
