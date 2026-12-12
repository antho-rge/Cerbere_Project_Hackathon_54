import type { Version } from "../state/appState.ts";

export type MapPalette = {
  paper: string;
  ink: string;
  inkSoft: string;
  contour: string;
  contourIndex: string;
  forest: string;
  hydro: string;
  threat: string;
  threatSoft: string;
  grid: string;
  friendly: string;
  shadow: string;
  highlight: string;
  camera: string;
  cameraActive: string;
};

const PALETTES: Record<Version, MapPalette> = {
  jour: {
    paper: "#eceeee",
    ink: "#14171a",
    inkSoft: "#586067",
    contour: "#c9cdd0",
    contourIndex: "#a9afb4",
    forest: "#e4e6e6",
    hydro: "#55653a",
    threat: "#cf2f17",
    threatSoft: "#cf2f17",
    grid: "#9aa1a7",
    friendly: "#14171a",
    shadow: "#7d858c",
    highlight: "#ffffff",
    camera: "#2456c8",
    cameraActive: "#e39400",
  },
  nuit: {
    paper: "#101315",
    ink: "#e2e4e6",
    inkSoft: "#8c939a",
    contour: "#262b2f",
    contourIndex: "#363c41",
    forest: "#14171a",
    hydro: "#a3b37d",
    threat: "#ff5a3c",
    threatSoft: "#ff5a3c",
    grid: "#4a5157",
    friendly: "#e2e4e6",
    shadow: "#000000",
    highlight: "#20252a",
    camera: "#7fa8ff",
    cameraActive: "#ffc23a",
  },
};

export function paletteFor(version: Version): MapPalette {
  return PALETTES[version];
}
