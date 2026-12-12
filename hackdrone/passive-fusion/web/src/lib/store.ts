import { create } from "zustand";
import { storeGet } from "./format";
import type { CalSummary, HistPoint, Roi, StatePayload } from "./types";

export type DrawerId = "cal" | "sigint" | "diag" | null;

interface FeedStore {
  last: StatePayload | null;
  history: HistPoint[];
  linkOk: boolean;
  models: CalSummary | null;
  /** Bumped on every new spectrum frame ingested by fftbuf (peak / waterfall / decoders). */
  rev: number;
  decoderRes: DecoderResult | null;
}

export const useFeed = create<FeedStore>(() => ({
  last: null,
  history: [],
  linkOk: false,
  models: null,
  rev: 0,
  decoderRes: null,
}));

export interface ViewStore {
  drawer: DrawerId;
  // spectrum
  showPeak: boolean;
  delta: boolean;
  frozen: boolean;
  zoom: [number, number] | null;
  roi: Roi | null;
  hoverHz: number | null;
  drag: { startHz: number; curHz: number; moved: boolean } | null;
  // waterfall
  palette: string;
  wfLo: number;
  wfHi: number;
  wfCustom: boolean;
  // alert
  alertEnabled: boolean;
  audioBlocked: boolean;
  overlay: boolean;
}

const savedPalette = storeGet("pf.palette");

export const useView = create<ViewStore>(() => ({
  drawer: null,
  showPeak: true,
  delta: false,
  frozen: false,
  zoom: null,
  roi: null,
  hoverHz: null,
  drag: null,
  palette: savedPalette && savedPalette in { phosphor: 1, thermal: 1, turbo: 1, gray: 1 } ? savedPalette : "phosphor",
  wfLo: -110,
  wfHi: -50,
  wfCustom: false,
  alertEnabled: storeGet("pf.alert") !== "0",
  audioBlocked: false,
  overlay: false,
}));

export const setView = (p: Partial<ViewStore>) => useView.setState(p);

// --- PF_FFT plugin registry (public/fft_plugins.js, window.PF_FFT) ------------------------------------------
export interface DecoderResult {
  metrics: {
    fCenterHz: number;
    bwHz: number;
    pIntDbm: number;
    snrDb: number;
    obwHz: number;
    crestDb: number;
    signature: string;
  } | null;
  output: { summary?: string; lines?: string[] } | null;
}

export interface PfFft {
  processFrame(ctx: Record<string, unknown>): DecoderResult;
  listDecoders(): { id: string; name: string; description?: string }[];
  getActiveDecoder(): string;
  setActiveDecoder(id: string): void;
  captureState(): { active: boolean; count: number; max: number };
  startCapture(): void;
  stopCapture(): void;
  exportJson(): number;
  exportCsv(): number;
}

export const pfFft = (): PfFft | null => (window as unknown as { PF_FFT?: PfFft }).PF_FFT ?? null;
