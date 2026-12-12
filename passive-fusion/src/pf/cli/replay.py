"""pf-replay: resend a pf-fusion message log (runs/msgs-*.jsonl) over UDP, with its timing (SPEC §7.14)."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import socket
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from pf.config import PORT_CONTRACT, PORT_TELEMETRY

TELEMETRY_SRCS = frozenset({"rsa_spectrum", "truth"})
LATE_TOLERANCE_S = 0.5  # if we fall further behind than this, re-anchor the timeline instead of bursting


@dataclass(frozen=True, slots=True)
class LogLine:
    t_rx: float
    port: int
    raw: str
    telemetry: bool  # side channel (rsa_spectrum, truth) rather than contract


def _is_telemetry(raw: str, port: int) -> bool:
    """Classify a datagram: by its first line's `src`, else by the default port numbers."""
    first = raw.split("\n", 1)[0]
    try:
        obj = json.loads(first)
    except (ValueError, RecursionError):
        obj = None
    if isinstance(obj, dict) and isinstance(obj.get("src"), str):
        return obj["src"] in TELEMETRY_SRCS
    return port == PORT_TELEMETRY


def read_log(path: Path, err: TextIO | None = None) -> list[LogLine]:
    """Parse a server log `{"t_rx","port","raw"}` per line; malformed lines are skipped (counted on `err`)."""
    lines: list[LogLine] = []
    bad = 0
    with path.open(encoding="utf-8", errors="replace") as f:
        for text in f:
            if not text.strip():
                continue
            try:
                obj = json.loads(text)
                t_rx, port, raw = float(obj["t_rx"]), int(obj["port"]), obj["raw"]
                if not isinstance(raw, str) or not math.isfinite(t_rx):
                    raise ValueError
            except (ValueError, TypeError, KeyError, RecursionError):
                bad += 1
                continue
            lines.append(LogLine(t_rx, port, raw, _is_telemetry(raw, port)))
    lines.sort(key=lambda ln: ln.t_rx)  # stable: keeps file order for equal times
    if bad and err is not None:
        print(f"pf-replay : {bad} ligne(s) illisible(s) ignorée(s) dans {path}", file=err)
    return lines


def destination(line: LogLine, args: argparse.Namespace) -> int:
    """Original port, unless remapped with --port / --telemetry-port."""
    remap = args.telemetry_port if line.telemetry else args.port
    return line.port if remap is None else remap


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pf-replay",
        description="Rejoue un journal de pf-fusion (runs/msgs-*.jsonl) en UDP, au rythme d'origine.",
    )
    p.add_argument("file", type=Path, metavar="FICHIER.jsonl", help="journal écrit par pf-fusion")
    p.add_argument("--host", default="127.0.0.1", help="hôte destinataire (défaut : 127.0.0.1)")
    p.add_argument("--speed", type=float, default=1.0, help="facteur d'accélération (défaut : 1)")
    p.add_argument("--loop", action="store_true", help="reboucler le journal")
    p.add_argument("--port", type=int, default=None,
                   help=f"port des messages du contrat (défaut : port du journal, en général {PORT_CONTRACT})")
    p.add_argument("--telemetry-port", type=int, default=None,
                   help=f"port de l'annexe spectre/vérité (défaut : port du journal, en général {PORT_TELEMETRY})")
    p.add_argument("--no-telemetry", action="store_true", help="ne rejouer que les messages du contrat")
    p.add_argument("--max-seconds", type=float, default=None, help="durée réelle maximale (s)")
    return p


def run(
    args: argparse.Namespace,
    sink: list | None = None,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    err: TextIO = sys.stderr,
) -> int:
    """Send every logged datagram to its port, keeping the `t_rx` gaps (divided by --speed).

    With `sink` (a list), append `(port, bytes)` instead of sending over UDP.
    """
    if args.speed <= 0:
        print("Erreur : --speed doit être > 0", file=err)
        return 2
    try:
        lines = read_log(args.file, err)
    except OSError as e:
        print(f"Erreur : impossible de lire {args.file} ({e})", file=err)
        return 1
    if args.no_telemetry:
        lines = [ln for ln in lines if not ln.telemetry]
    if not lines:
        print(f"Erreur : aucun message à rejouer dans {args.file}", file=err)
        return 1

    t_first = lines[0].t_rx
    span = lines[-1].t_rx - t_first
    gaps = [b.t_rx - a.t_rx for a, b in itertools.pairwise(lines) if b.t_rx > a.t_rx]
    loop_period = span + (statistics.median(gaps) if gaps else 0.5)

    sock = None if sink is not None else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    n_contract = n_telemetry = 0
    start = clock()
    anchor = start  # real time of log time t_first (+ loop offset)
    deadline = None if args.max_seconds is None else start + args.max_seconds
    print(f"pf-replay : {len(lines)} datagrammes, {span:.1f} s, vers {args.host} (×{args.speed:g})", file=err)
    try:
        loop_index = 0
        while True:
            for ln in lines:
                target = anchor + (loop_index * loop_period + ln.t_rx - t_first) / args.speed
                if deadline is not None and target > deadline:
                    return 0
                now = clock()
                if target > now:
                    sleep(target - now)
                elif target < now - LATE_TOLERANCE_S:
                    anchor += now - target  # we were stalled: shift the timeline, never burst
                data = ln.raw.encode("utf-8")
                port = destination(ln, args)
                if sink is not None:
                    sink.append((port, data))
                else:
                    assert sock is not None
                    try:
                        sock.sendto(data, (args.host, port))
                    except OSError as e:
                        print(f"pf-replay : envoi vers {args.host}:{port} impossible ({e})", file=err)
                if ln.telemetry:
                    n_telemetry += 1
                else:
                    n_contract += 1
            if not args.loop:
                break
            loop_index += 1
    except KeyboardInterrupt:
        pass
    finally:
        if sock is not None:
            sock.close()
    print(f"pf-replay : terminé ({n_contract} contrat, {n_telemetry} annexe)", file=err)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
