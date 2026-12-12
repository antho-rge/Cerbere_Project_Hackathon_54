#!/usr/bin/env python3
"""Fake `rtl_sdr` for tests and demos: never touches any hardware.

Same options as the real tool (-f -s -g -p -n -d, output file `-` = stdout). Writes the cu8 of a
`radar.sim.IQSimulator` on stdout: profile deduced from -f (rx center of a known profile, else
`wide`), scenario from $FAKE_RTL_SCENARIO (default `approach`). The scenario loops forever
(a new simulator, next seed, at each end). Paced at real time unless $FAKE_RTL_FAST=1.
$FAKE_RTL_FAIL=nodevice simulates a missing dongle (exit 1).

-g is honoured like the real tool: `(int)(gain*10) == 0` (e.g. `-g 0`) selects the AGC (simulated as
the highest gain, with a warning on stderr), otherwise the nearest gain of the R828D table is used.
The direct-path level and the receiver noise follow the gain relative to the simulator reference
(same model as `radar gain-scan --source sim`), so strong signals clip at high gain.
-s is honoured when the resulting configuration is valid.
"""

import argparse
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from radar.config import PROFILES, RadarConfig  # noqa: E402
from radar.diag import RTL_GAINS_DB, SIM_REF_GAIN_DB  # noqa: E402
from radar.iqformat import complex_to_cu8  # noqa: E402
from radar.sim import IQSimulator, scenario  # noqa: E402

CHUNK_S = 0.05
AGC_GAIN_DB = RTL_GAINS_DB[-1]  # crude AGC model: pumps up to the highest gain


def _effective_gain(arg: str) -> float | None:
    """Gain applied by the real rtl_sdr for `-g arg`; None = automatic gain (AGC)."""
    tenths = int(float(arg) * 10)
    if tenths == 0:
        return None
    return min(RTL_GAINS_DB, key=lambda g: abs(g * 10 - tenths))


def _profile_for(freq_hz):
    if freq_hz is not None:
        for name, p in PROFILES.items():
            if abs(p["rx_center_hz"] - freq_hz) < 1.0:
                return name
    return "wide"


def main() -> int:
    p = argparse.ArgumentParser(prog="rtl_sdr", add_help=False)
    p.add_argument("-f", type=float, dest="freq_hz")
    p.add_argument("-s", type=float, dest="sample_rate", default=2_048_000)
    p.add_argument("-g", dest="gain", default="0")
    p.add_argument("-p", type=int, dest="ppm", default=0)
    p.add_argument("-n", type=int, dest="num_samples", default=0)
    p.add_argument("-d", dest="device", default="0")
    p.add_argument("-b", type=int, dest="out_block_size")
    p.add_argument("-S", action="store_true", dest="sync")
    p.add_argument("filename")
    args = p.parse_args()

    err = sys.stderr
    if os.environ.get("FAKE_RTL_FAIL") == "nodevice":
        print("No supported devices found.", file=err, flush=True)
        return 1
    print("Found 1 device(s):", file=err)
    print("  0:  RTLSDRBlog, Blog V4, SN: 00000001", file=err)
    print("", file=err)
    print("Using device 0: Generic RTL2832U OEM", file=err)
    print("Found Rafael Micro R828D tuner", file=err)
    print("RTL-SDR Blog V4 Detected", file=err)
    print(f"Sampling at {int(args.sample_rate)} S/s.", file=err)
    if args.freq_hz is not None:
        print(f"Tuned to {int(args.freq_hz)} Hz.", file=err)
    gain = _effective_gain(args.gain)
    if gain is None:
        print("Tuner gain set to automatic.", file=err)
        print("fake rtl_sdr : AVERTISSEMENT -g 0 = gain automatique (AGC), pas 0 dB manuel", file=err)
        gain = AGC_GAIN_DB
    else:
        print(f"Tuner gain set to {gain:.2f} dB.", file=err)
    print("Reading samples in async mode...", file=err, flush=True)

    profile = _profile_for(args.freq_hz)
    cfg = RadarConfig.from_profile(profile)
    if args.freq_hz is not None and abs(cfg.rx_center_hz - args.freq_hz) >= 1.0:
        try:
            c2 = cfg.replace(rx_center_hz=args.freq_hz)
            c2.validate()
            cfg = c2
        except ValueError:
            pass
    if args.sample_rate and int(args.sample_rate) != cfg.rx_sample_rate:
        try:
            c2 = cfg.replace(rx_sample_rate=int(args.sample_rate))
            c2.validate()
            cfg = c2
        except ValueError:
            pass
    fs = int(cfg.rx_sample_rate)
    name = os.environ.get("FAKE_RTL_SCENARIO") or "approach"
    try:
        params0, targets, duration = scenario(name)
    except ValueError as e:
        print(f"fake rtl_sdr : {e}", file=err, flush=True)
        return 1
    d = gain - SIM_REF_GAIN_DB
    if d:
        params0 = replace(params0, direct_dbfs=params0.direct_dbfs + d,
                          noise_rms_lsb=params0.noise_rms_lsb * 10.0 ** (d / 20.0))
    fast = os.environ.get("FAKE_RTL_FAST") == "1"
    chunk = int(fs * CHUNK_S)
    period = int(round(duration * fs))
    limit = args.num_samples if args.num_samples > 0 else None

    if args.filename == "-":
        out = sys.stdout.buffer
    else:
        out = open(args.filename, "wb")

    loop = 0
    sim = IQSimulator(cfg, replace(params0, seed=params0.seed + loop), targets)
    in_period = 0
    written = 0
    start = time.monotonic()
    try:
        while limit is None or written < limit:
            n = min(chunk, period - in_period)
            if limit is not None:
                n = min(n, limit - written)
            out.write(complex_to_cu8(sim.read(n)).tobytes())
            out.flush()
            written += n
            in_period += n
            if in_period >= period:
                loop += 1
                sim = IQSimulator(cfg, replace(params0, seed=params0.seed + loop), targets)
                in_period = 0
            if not fast:
                delay = start + written / fs - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
    except KeyboardInterrupt:
        print("Signal caught, exiting!", file=err, flush=True)
    except (BrokenPipeError, OSError):
        # reader went away (EPIPE): silence the final flush of stdout
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except OSError:
            pass
        return 0
    print("User cancel, exiting...", file=err, flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
