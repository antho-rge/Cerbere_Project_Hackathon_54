"""pf-sim: replay a scenario as contract messages over UDP in real time (SPEC §7.11)."""

from __future__ import annotations

import argparse
import dataclasses
import signal
import sys
import threading
import time
from collections.abc import Callable

from pf.config import PORT_CONTRACT, PORT_TELEMETRY
from pf.contract import UdpSender
from pf.scenario import SCENARIOS
from pf.sim_msgs import SimConfig, Truth, generate

LATE_TOLERANCE_S = 0.5  # events more than this late (t0 in the past) are skipped, not sent in a burst


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pf-sim", description="Simulateur de messages rsa/radar (contrat UDP).")
    p.add_argument("--scenario", default="demo", choices=sorted(SCENARIOS), help="scénario (défaut : demo)")
    p.add_argument("--host", default="127.0.0.1", help="hôte destinataire du contrat")
    p.add_argument(
        "--telemetry-host",
        default="127.0.0.1",
        help="hôte du canal annexe (vérité) ; pf-fusion ne l'écoute que sur 127.0.0.1",
    )
    p.add_argument("--port", type=int, default=PORT_CONTRACT, help="port UDP du contrat")
    p.add_argument("--telemetry-port", type=int, default=PORT_TELEMETRY, help="port UDP annexe (vérité)")
    p.add_argument("--only", choices=("rsa", "radar"), default=None, help="n'émettre qu'une chaîne")
    p.add_argument("--speed", type=float, default=1.0, help="facteur d'accélération du temps")
    p.add_argument("--seed", type=int, default=0, help="graine aléatoire")
    p.add_argument("--loop", action="store_true", help="reboucler le scénario")
    p.add_argument("--no-truth", action="store_true", help="ne pas émettre la vérité terrain")
    p.add_argument("--max-seconds", type=float, default=None, help="durée réelle maximale (s)")
    p.add_argument(
        "--t0",
        type=float,
        default=None,
        help="origine Unix du scénario (défaut : maintenant) ; sert à synchroniser plusieurs pf-sim",
    )
    return p


STOP_SIGNALS = tuple(getattr(signal, n) for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n))


def install_stop_handlers() -> None:
    """Turn SIGTERM/SIGHUP into KeyboardInterrupt so every `finally:` runs (sources, recorder).

    Further stop signals are ignored afterwards so they cannot interrupt the clean-up itself
    (the scripts send SIGKILL after 5 s if the process is really stuck).
    """

    def _handler(signum: int, _frame: object) -> None:
        for s in STOP_SIGNALS:
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt

    if threading.current_thread() is not threading.main_thread():
        return  # signal.signal() only works in the main thread (main() called from a test thread)
    for s in STOP_SIGNALS:
        signal.signal(s, _handler)


def truth_to_dict(truth: Truth, t: float) -> dict:
    return {
        "src": "truth",
        "t": round(t, 3),
        "present": truth.present,
        "range_m": None if truth.range_m is None else round(truth.range_m, 1),
        "v_radial_mps": None if truth.v_radial_mps is None else round(truth.v_radial_mps, 2),
    }


def run(
    args: argparse.Namespace,
    sink: list | None = None,
    *,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Pace the scenario in real time. With `sink`, append ("contract", Msg) / ("truth", dict) instead of UDP.

    Scenario virtual time tv maps to real time t0 + (loop_index * duration + tv) / speed;
    the `t` of every message is the real send time.
    """
    if args.speed <= 0:
        raise ValueError("--speed must be > 0")
    scenario = SCENARIOS[args.scenario]
    cfg = SimConfig()
    start = clock()
    t0 = start if args.t0 is None else args.t0
    deadline = None if args.max_seconds is None else start + args.max_seconds

    contract = telemetry = None
    if sink is None:
        contract = UdpSender(args.host, args.port)
        if not args.no_truth:
            telemetry = UdpSender(args.telemetry_host, args.telemetry_port)

    def emit(kind: str, payload) -> None:
        if sink is not None:
            sink.append((kind, payload))
        elif kind == "contract":
            assert contract is not None
            contract.send(payload)
        else:
            assert telemetry is not None
            telemetry.send_raw(payload)

    try:
        loop_index = 0
        while True:
            base = loop_index * scenario.duration_s
            for tv, item in generate(scenario, cfg, seed=args.seed + loop_index, only=args.only):
                target = t0 + (base + tv) / args.speed
                if deadline is not None and target > deadline:
                    return 0
                now = clock()
                if target < now - LATE_TOLERANCE_S:
                    continue
                if target > now:
                    sleep(target - now)
                if isinstance(item, Truth):
                    if args.no_truth:
                        continue
                    emit("truth", truth_to_dict(item, clock()))
                else:
                    emit("contract", dataclasses.replace(item, t=clock()))
            if not args.loop or scenario.duration_s <= 0:
                return 0
            loop_index += 1
    except KeyboardInterrupt:
        return 0
    finally:
        for s in (contract, telemetry):
            if s is not None:
                s.close()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    install_stop_handlers()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
