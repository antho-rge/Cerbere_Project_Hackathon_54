"""pf-report: replay a pf-fusion message log in virtual time and write a Markdown summary (SPEC §9.4, B4)."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from pf import calibration
from pf.contract import ContractError, decode
from pf.fusion.tracker import FusionConfig, FusionEngine, FusionState

SAMPLE_HZ = 5.0
ANNEX_SOURCES = ("truth", "rsa_spectrum")
TRUTH_MAX_AGE_S = 0.5  # a truth sample older than this does not describe the current state
DEFAULT_MERGE_GAP_S = 2.0
MAX_GAP_S = 60.0  # silences longer than this are skipped, not sampled (review #20)
GAP_TAIL_S = 10.0  # ... after this much sampling past the last message (> FusionConfig.drop_s)
VERDICT_TEXT = {
    "none": "RAS",
    "passive": "passif seul",
    "radar_only": "radar seul (non confirmé)",
    "confirmed": "confirmé (passif + radar)",
}


@dataclass(frozen=True, slots=True)
class Event:
    t_rx: float
    port: int | None
    raw: str


@dataclass(frozen=True, slots=True)
class Period:
    start: float
    end: float
    verdict: str  # dominant non-"none" verdict

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(slots=True)
class Report:
    path: str = ""
    t_first: float | None = None
    t_last: float | None = None
    counts: Counter = field(default_factory=Counter)  # per source: rsa, radar, truth, rsa_spectrum, other
    contract_errors: Counter = field(default_factory=Counter)  # per guessed source ("?" if unknown)
    annex_errors: int = 0
    log_errors: int = 0  # unreadable log lines
    verdict_time: dict[str, float] = field(default_factory=dict)
    periods: list[Period] = field(default_factory=list)
    min_range: tuple[float, float, float | None] | None = None  # (t, range, sigma)
    max_approach: tuple[float, float] | None = None  # (t, speed m/s, positive = approaching)
    p0: tuple[float, float, int] | None = None  # (offset, sigma, n_updates)
    skew: dict[str, float] = field(default_factory=dict)
    truth_errors: list[float] = field(default_factory=list)  # |fused − truth| per sample
    truth_rel_errors: list[float] = field(default_factory=list)
    n_samples: int = 0
    gaps: list[tuple[float, float]] = field(default_factory=list)  # skipped silences (start, end)

    @property
    def duration(self) -> float:
        if self.t_first is None or self.t_last is None:
            return 0.0
        return self.t_last - self.t_first


# ---------------------------------------------------------------------------------------- reading
def read_log(lines: Iterable[str], report: Report) -> list[Event]:
    """Parse `{"t_rx","port","raw"}` lines; unreadable lines are counted, never raised. Sorted by t_rx."""
    events: list[Event] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            t_rx = float(obj["t_rx"])
            raw = obj["raw"]
            port = obj.get("port")
            if not isinstance(raw, str) or not math.isfinite(t_rx):
                raise ValueError("bad entry")
            events.append(Event(t_rx, int(port) if isinstance(port, int | float) else None, raw))
        except (ValueError, KeyError, TypeError, RecursionError):
            report.log_errors += 1
    events.sort(key=lambda e: e.t_rx)
    return events


def _json_obj(raw: str) -> dict | None:
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _finite(x: object) -> float | None:
    if isinstance(x, bool) or not isinstance(x, int | float):
        return None
    return float(x) if math.isfinite(x) else None


# ---------------------------------------------------------------------------------------- replay
class _Replayer:
    def __init__(self, engine: FusionEngine, report: Report, telemetry_port: int) -> None:
        self.engine = engine
        self.r = report
        self.telemetry_port = telemetry_port
        self.skews: dict[str, list[float]] = {}
        self.truth: list[tuple[float, float | None]] = []  # (t_rx, range or None when absent)

    def feed(self, ev: Event) -> None:
        for raw in ev.raw.split("\n"):
            if raw.strip():
                self._line(raw, ev)

    def _line(self, raw: str, ev: Event) -> None:
        obj = _json_obj(raw)
        src = obj.get("src") if obj is not None else None
        if obj is not None and src in ANNEX_SOURCES:
            self.r.counts[src] += 1
            if src == "truth":
                rng = _finite(obj.get("range_m")) if obj.get("present", True) else None
                self.truth.append((ev.t_rx, rng))
            return
        if obj is None and ev.port == self.telemetry_port:
            self.r.annex_errors += 1
            return
        try:
            msg = decode(raw)
        except ContractError:
            guessed = src if src in ("rsa", "radar") else None
            if guessed is None and ev.port == self.telemetry_port:
                self.r.annex_errors += 1
                return
            self.r.contract_errors[guessed or "?"] += 1
            self.engine.on_error(guessed)
            return
        self.r.counts[msg.src] += 1
        if msg.t is not None:
            self.skews.setdefault(msg.src, []).append(msg.t - ev.t_rx)
        self.engine.on_message(msg, ev.t_rx)

    def truth_at(self, t: float, idx: int) -> tuple[float | None, int]:
        """Latest truth range at t (None if absent or stale); idx is a moving cursor into self.truth."""
        while idx + 1 < len(self.truth) and self.truth[idx + 1][0] <= t:
            idx += 1
        if not self.truth or self.truth[idx][0] > t or t - self.truth[idx][0] > TRUTH_MAX_AGE_S:
            return None, idx
        return self.truth[idx][1], idx


def replay(events: Sequence[Event], engine: FusionEngine, report: Report, *, telemetry_port: int = 5006,
           sample_hz: float = SAMPLE_HZ, merge_gap_s: float = DEFAULT_MERGE_GAP_S) -> list[FusionState]:
    """Feed every event at its t_rx and sample engine.state() on a regular grid; fill `report`."""
    if not events:
        return []
    rp = _Replayer(engine, report, telemetry_port)
    report.t_first, report.t_last = events[0].t_rx, events[-1].t_rx
    dt = 1.0 / sample_hz
    states: list[FusionState] = []
    i = 0
    k = 0
    truth_idx = 0
    while True:
        tg = report.t_first + k * dt
        if tg > report.t_last + 1e-9:
            break
        while i < len(events) and events[i].t_rx <= tg:
            rp.feed(events[i])
            i += 1
        if (i < len(events) and events[i].t_rx - tg > MAX_GAP_S
                and i > 0 and tg - events[i - 1].t_rx >= GAP_TAIL_S):
            # Long silence (clock jump, corrupted t_rx, restart): once the track had GAP_TAIL_S to coast
            # and drop, jump to the next message instead of sampling an empty (maybe huge) gap.
            k_next = math.floor((events[i].t_rx - report.t_first) / dt)
            report.gaps.append((tg, report.t_first + k_next * dt))
            k = k_next
            continue
        st = engine.state(tg)
        states.append(st)
        if st.range_m is not None:
            tr, truth_idx = rp.truth_at(tg, truth_idx)
            if tr is not None:
                report.truth_errors.append(abs(st.range_m - tr))
                report.truth_rel_errors.append(abs(st.range_m - tr) / max(tr, 1.0))
        k += 1
    while i < len(events):  # events after the last grid point (sub-period remainder)
        rp.feed(events[i])
        i += 1
    report.skew = {src: statistics.median(v) for src, v in rp.skews.items() if v}
    _summarise(states, report, dt, merge_gap_s)
    return states


def _summarise(states: Sequence[FusionState], r: Report, dt: float, merge_gap_s: float) -> None:
    r.n_samples = len(states)
    for st in states:
        r.verdict_time[st.verdict] = r.verdict_time.get(st.verdict, 0.0) + dt
        if st.range_m is not None and (r.min_range is None or st.range_m < r.min_range[1]):
            r.min_range = (st.t, st.range_m, st.range_sigma_m)
        if st.approaching and st.v_radial_mps is not None:
            speed = -st.v_radial_mps
            if r.max_approach is None or speed > r.max_approach[1]:
                r.max_approach = (st.t, speed)
        if st.p0_offset_db is not None and st.p0_offset_sigma_db is not None:
            r.p0 = (st.p0_offset_db, st.p0_offset_sigma_db, st.p0_updates)
    r.periods = detection_periods(states, dt, merge_gap_s)


def detection_periods(states: Sequence[FusionState], dt: float, merge_gap_s: float) -> list[Period]:
    """Runs of `detected` samples; gaps shorter than merge_gap_s are bridged. End = last detected sample + dt."""
    runs: list[list[FusionState]] = []
    last_t: float | None = None
    for st in states:
        if not st.detected:
            continue
        if runs and last_t is not None and st.t - last_t <= merge_gap_s + 1e-9:
            runs[-1].append(st)
        else:
            runs.append([st])
        last_t = st.t
    periods = []
    for run in runs:
        votes = Counter(st.verdict for st in run if st.verdict != "none")
        verdict = max(votes.items(), key=lambda kv: (kv[1], kv[0] == "confirmed"))[0] if votes else "none"
        periods.append(Period(run[0].t, run[-1].t + dt, verdict))
    return periods


# ---------------------------------------------------------------------------------------- rendering
def _fr(x: float, nd: int = 1) -> str:
    s = f"{x:.{nd}f}"
    if float(s) == 0.0:
        s = s.lstrip("-")
    return s.replace(".", ",").replace("-", "−")


def _clock(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t))


def _when(t: float, r: Report) -> str:
    rel = t - (r.t_first or 0.0)
    return f"t+{_fr(rel)} s ({_clock(t)})"


def render(r: Report) -> str:
    out: list[str] = [f"# Rapport de vol — `{r.path}`", ""]
    out += ["## Journal", ""]
    if r.t_first is None:
        out += ["Journal vide : aucun message lisible.", ""]
    else:
        out.append(f"- Début : {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r.t_first))}")
        out.append(f"- Durée : {_fr(r.duration)} s")
        out.append(f"- États échantillonnés : {r.n_samples} (à {_fr(SAMPLE_HZ, 0)} Hz)")
        for a, b in r.gaps:
            out.append(f"- Trou de {_fr(b - a, 0)} s sans message, sauté : de {_when(a, r)} à {_when(b, r)} "
                       "(saut d'horloge ou ligne corrompue ?)")
        out.append("")
    out += ["## Messages", "", "| Source | Messages | Erreurs |", "|---|---:|---:|"]
    for src in ("rsa", "radar", "truth", "rsa_spectrum"):
        err = r.contract_errors.get(src, 0) if src in ("rsa", "radar") else ""
        out.append(f"| {src} | {r.counts.get(src, 0)} | {err} |")
    if r.contract_errors.get("?"):
        out.append(f"| inconnue | 0 | {r.contract_errors['?']} |")
    out.append("")
    total = sum(r.contract_errors.values())
    out.append(f"Erreurs : {total} ligne(s) invalide(s) sur le contrat, {r.annex_errors} sur le canal annexe, "
               f"{r.log_errors} ligne(s) de journal illisible(s).")
    out.append("")

    out += ["## Périodes de détection", ""]
    if not r.periods:
        out += ["Aucune détection.", ""]
    else:
        out += ["| # | Début | Fin | Durée | Verdict dominant |", "|---:|---|---|---:|---|"]
        for n, p in enumerate(r.periods, 1):
            out.append(f"| {n} | {_when(p.start, r)} | {_when(p.end, r)} | {_fr(p.duration)} s | "
                       f"{VERDICT_TEXT.get(p.verdict, p.verdict)} |")
        out.append("")

    out += ["## Temps par verdict", "", "| Verdict | Durée | Part |", "|---|---:|---:|"]
    span = sum(r.verdict_time.values()) or 1.0
    for v in ("confirmed", "passive", "radar_only", "none"):
        d = r.verdict_time.get(v, 0.0)
        out.append(f"| {VERDICT_TEXT[v]} (`{v}`) | {_fr(d)} s | {_fr(100.0 * d / span, 0)} % |")
    out.append("")

    out += ["## Piste", ""]
    if r.min_range is None:
        out.append("- Distance minimale : aucune piste.")
    else:
        t, rng, sig = r.min_range
        s = f" ± {_fr(sig)} m" if sig is not None else ""
        out.append(f"- Distance minimale : {_fr(rng)} m{s}, à {_when(t, r)}")
    if r.max_approach is None:
        out.append("- Vitesse d'approche maximale : aucune approche significative.")
    else:
        out.append(f"- Vitesse d'approche maximale : {_fr(r.max_approach[1])} m/s, à {_when(r.max_approach[0], r)}")
    out.append("")

    out += ["## Recalage P0", ""]
    if r.p0 is None:
        out.append("- Aucune bande détectée : pas de décalage P0.")
    else:
        off, sig, n = r.p0
        out.append(f"- Décalage P0 final : {_fr(off)} dB ± {_fr(sig)} dB")
        out.append(f"- Nombre de recalages : {n}")
    out.append("")

    out += ["## Horloges", ""]
    if not r.skew:
        out.append("- Aucun message horodaté.")
    for src in sorted(r.skew):
        out.append(f"- {src} : écart médian `t_message − t_arrivée` = {_fr(r.skew[src], 3)} s")
    out.append("")

    if r.counts.get("truth"):
        out += ["## Vérité terrain", ""]
        if r.truth_errors:
            out.append(f"- Erreur médiane de distance (fusion − vérité) : {_fr(statistics.median(r.truth_errors))} m "
                       f"({_fr(100.0 * statistics.median(r.truth_rel_errors), 0)} %), "
                       f"sur {len(r.truth_errors)} échantillons")
        else:
            out.append("- Aucun échantillon avec à la fois une piste et une vérité.")
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------------------- CLI
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pf-report",
                                description="Rejoue un journal runs/msgs-*.jsonl et écrit un résumé Markdown.")
    p.add_argument("log", type=Path, metavar="FICHIER.jsonl", help="journal écrit par pf-fusion")
    p.add_argument("--out", type=Path, default=None, help="fichier Markdown de sortie (défaut : sortie standard)")
    p.add_argument("--cal", type=Path, default=None, help="fichier de calibration (défaut : modèles par défaut)")
    p.add_argument("--radar-v-sign", type=float, default=1.0, choices=(1.0, -1.0),
                   help="−1 si la chaîne radar compte la vitesse dans l'autre sens")
    p.add_argument("--telemetry-port", type=int, default=5006,
                   help="port du canal annexe dans le journal (défaut : 5006)")
    p.add_argument("--merge-gap", type=float, default=DEFAULT_MERGE_GAP_S,
                   help="trous de détection plus courts fusionnés, en s (défaut : 2)")
    return p


def make_report(lines: Iterable[str], *, path: str = "", models: dict | None = None,
                radar_v_sign: float = 1.0, telemetry_port: int = 5006,
                merge_gap_s: float = DEFAULT_MERGE_GAP_S) -> Report:
    report = Report(path=path)
    events = read_log(lines, report)
    engine = FusionEngine(FusionConfig(radar_v_sign=radar_v_sign), models=models)
    replay(events, engine, report, telemetry_port=telemetry_port, merge_gap_s=merge_gap_s)
    return report


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with args.log.open(encoding="utf-8", errors="replace") as f:
            report = make_report(f, path=str(args.log), models=calibration.load(args.cal),
                                 radar_v_sign=args.radar_v_sign, telemetry_port=args.telemetry_port,
                                 merge_gap_s=args.merge_gap)
    except OSError as e:
        print(f"Erreur : impossible de lire {args.log} ({e}).", file=sys.stderr)
        return 1
    text = render(report) + "\n"
    if args.out is None:
        sys.stdout.write(text)
        return 0
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    except OSError as e:
        print(f"Erreur : impossible d'écrire {args.out} ({e}).", file=sys.stderr)
        return 1
    print(f"Rapport écrit : {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
