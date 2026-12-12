#!/usr/bin/env python3
"""Fake `hackrf_transfer` for tests: never touches any hardware, never emits RF.

Accepts the same options as the real tool, checks that the -t file exists,
logs its arguments (one JSON line) to $FAKE_HACKRF_LOG if set, prints a
realistic banner on stderr, then waits for SIGINT and exits 0.
$FAKE_HACKRF_FAIL=noboard simulates a missing board (exit 1).
"""

import argparse
import json
import os
import signal
import sys
import time


def main() -> int:
    p = argparse.ArgumentParser(prog="hackrf_transfer", add_help=False)
    p.add_argument("-t", dest="tx_file")
    p.add_argument("-r", dest="rx_file")
    p.add_argument("-R", action="store_true", dest="repeat")
    p.add_argument("-f", type=int, dest="freq_hz")
    p.add_argument("-s", type=int, dest="sample_rate")
    p.add_argument("-b", type=int, dest="bb_filter")
    p.add_argument("-a", type=int, choices=(0, 1), dest="amp")
    p.add_argument("-x", type=int, dest="vga_gain")
    p.add_argument("-l", type=int, dest="lna_gain")
    p.add_argument("-g", type=int, dest="rx_vga_gain")
    p.add_argument("-n", type=int, dest="num_samples")
    p.add_argument("-d", dest="serial")
    args = p.parse_args()

    log = os.environ.get("FAKE_HACKRF_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(sys.argv[1:]) + "\n")

    if args.tx_file is None or not os.path.isfile(args.tx_file):
        print(f"Failed to open file: {args.tx_file}", file=sys.stderr, flush=True)
        return 1
    if os.environ.get("FAKE_HACKRF_FAIL") == "noboard":
        print("hackrf_open() failed: HACKRF_ERROR_NOT_FOUND (-5)", file=sys.stderr)
        print("No HackRF boards found.", file=sys.stderr, flush=True)
        return 1

    stop = False

    def on_signal(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    fs = args.sample_rate or 10_000_000
    freq = args.freq_hz or 0
    print(f"call hackrf_set_sample_rate({fs} Hz/{fs / 1e6:.3f} MHz)", file=sys.stderr)
    if args.bb_filter:
        print(f"call hackrf_set_baseband_filter_bandwidth({args.bb_filter})", file=sys.stderr)
    print(f"call hackrf_set_freq({freq} Hz/{freq / 1e6:.3f} MHz)", file=sys.stderr)
    print(f"call hackrf_set_amp_enable({args.amp or 0})", file=sys.stderr)
    print("Stop with Ctrl-C", file=sys.stderr, flush=True)
    while not stop:
        time.sleep(0.05)
    print(f" {2 * fs / 1e6:.1f} MiB / 1.000 sec = {2 * fs / 1e6:.1f} MiB/second", file=sys.stderr)
    print("Caught signal 2", file=sys.stderr)
    print("Exiting...", file=sys.stderr)
    print("hackrf_close() done", file=sys.stderr)
    print("hackrf_exit() done", file=sys.stderr)
    print("exit", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
