// Shapes pushed by pf-fusion on /ws and served by /api/*. Every field may be missing or null: values come
// from the network, the UI never trusts them blindly (see isNum / get helpers in format.ts).

export type Verdict = "none" | "passive" | "radar_only" | "confirmed";

export interface SourceHealth {
  age_s: number | null;
  rate_hz: number | null;
  clock_skew_s: number | null;
  errors: number | null;
}

export interface FusionState {
  t: number;
  status: "no_drone" | "tracking" | "coasting";
  detected: boolean;
  verdict: Verdict;
  sources: string[];
  range_m: number | null;
  range_sigma_m: number | null;
  v_radial_mps: number | null;
  v_sigma_mps: number | null;
  approaching: boolean | null;
  eta_s: number | null;
  f_center_hz: number | null;
  bw_hz: number | null;
  p_dbm: number | null;
  passive_range_m: number | null;
  passive_range_sigma_m: number | null;
  radar_range_m: number | null;
  radar_range_sigma_m: number | null;
  p0_offset_db: number | null;
  p0_offset_sigma_db: number | null;
  p0_updates: number | null;
  health: Record<string, SourceHealth | undefined>;
}

export interface Emitter {
  f_center_hz: number;
  bw_hz?: number | null;
  p_dbm?: number | null;
  excess_db?: number | null;
  kind?: string | null;
  age_s?: number | null;
  primary?: boolean;
  stale?: boolean;
  signature?: string | null;
}

export interface Spectrum {
  src: "rsa_spectrum";
  t?: number | null;
  t_rx?: number | null;
  backend?: string | null;
  calibrated?: boolean | null;
  f_hz?: (number | null)[];
  p_dbm?: (number | null)[];
  ref_dbm?: (number | null)[] | null;
  bin_hz?: number | null;
  rbw_hz?: number | null;
  sweep_hz?: number | null;
  band_hz?: [number, number] | null;
  excess_db?: number | null;
  kind?: string | null;
  signature?: string | null;
  state?: string | null;
  baseline_progress?: number | null;
  overrange?: boolean | null;
  emitters?: Emitter[] | null;
}

export interface Shortcut {
  id: string;
  label: string;
  desc?: string;
  available?: boolean;
}

export interface Channel {
  id: string;
  band: string;
  label: string;
  group?: string;
  center_hz: number;
  bw_hz: number;
  lo_hz: number;
  hi_hz: number;
  available?: boolean;
}

export interface ChannelState {
  bounds_hz: [number, number][];
  listen_hz: [number, number][] | null;
  preset: string;
  channel_id: string | null;
  control_connected: boolean;
  full_spectrum?: boolean;
  full_spectrum_supported?: boolean;
  receiver_bounds_hz?: [number, number] | null;
  shortcuts: Shortcut[];
  channels: Channel[];
}

export interface Roi {
  f_lo_hz: number;
  f_hi_hz: number;
}

export interface Truth {
  t_rx?: number;
  present?: boolean;
  range_m?: number | null;
}

export interface StatePayload {
  type: "state";
  state: FusionState | null;
  spectrum: Spectrum | null;
  truth: Truth | null;
  channel: ChannelState | null;
  roi: unknown;
  server: { t: number; datagrams: number; invalid_lines: number; engine_errors: number } | null;
}

export interface HistPoint {
  t: number;
  range_m: number | null;
  range_sigma_m: number | null;
  passive_range_m: number | null;
  radar_range_m: number | null;
  truth_range_m: number | null;
  verdict: Verdict | null;
}

export interface CalModel {
  p0_dbm: number;
  n: number;
  d0_m: number;
  sigma_db: number;
  source?: "calibrated" | "default";
  fit?: string;
}

export interface CalPoint {
  range_m: number;
  p_dbm: number;
  p_std_db: number;
  n_samples: number;
  t: number;
}

export interface CalSummary {
  path: string;
  bands: Record<string, { model: CalModel; points: CalPoint[] }>;
}
