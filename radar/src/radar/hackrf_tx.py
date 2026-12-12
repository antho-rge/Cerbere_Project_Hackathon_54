"""HackRF transmitter process management and `radar tx` (spec §5.2, §6.8)."""

from __future__ import annotations

import argparse
import atexit
import collections
import os
import signal
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path

from radar.config import RadarConfig, add_common_args, config_from_args
from radar.txgen import build_command, write_tone_file

NO_BOARD_MARKER = "No HackRF boards found"
NO_BOARD_HELP = "aucun HackRF détecté (« No HackRF boards found ») : vérifier le câble USB et l'alimentation, puis `hackrf_info`"
RF_WARNING = "émission RF : accord des organisateurs requis"

PR_SET_PDEATHSIG = 1

# Every live transmitter, killed at interpreter exit as a last resort (never leave the HackRF emitting).
_LIVE: "weakref.WeakSet[HackrfTx]" = weakref.WeakSet()


def _kill_all_live() -> None:
    for tx in list(_LIVE):
        try:
            tx.stop(timeout=1.0)
        except Exception:  # pragma: no cover - best effort at exit
            pass


atexit.register(_kill_all_live)


def _child_dies_with_parent(parent_pid: int):
    """preexec_fn: on Linux, the child receives SIGTERM when its parent dies (prctl PR_SET_PDEATHSIG)."""

    def preexec() -> None:
        try:
            import ctypes

            libc = ctypes.CDLL(None, use_errno=True)
            libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGTERM), 0, 0, 0)
        except Exception:
            return
        if os.getppid() != parent_pid:  # parent already gone before prctl
            os.kill(os.getpid(), signal.SIGTERM)

    return preexec


def _raise_keyboard_interrupt(signum, frame):
    raise KeyboardInterrupt


def install_stop_signals() -> dict:
    """SIGTERM and SIGHUP behave like Ctrl-C (KeyboardInterrupt) so that `finally` blocks stop the
    transmitter. Main thread only; returns the previous handlers (see `restore_signals`)."""
    old = {}
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            old[sig] = signal.signal(sig, _raise_keyboard_interrupt)
        except (ValueError, OSError):  # not in the main thread
            pass
    return old


def restore_signals(old: dict) -> None:
    for sig, handler in old.items():
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError, TypeError):
            pass


def print_tx_banner(cfg: RadarConfig, allow_amp: bool, file=None) -> None:
    """Frequencies, gain and the mandatory RF reminder, printed before any emission (spec §5.2)."""
    out = file if file is not None else sys.stdout
    print(RF_WARNING, file=out)
    print(f"profil {cfg.profile}, centre HackRF {cfg.tx_center_hz / 1e6:.6f} MHz, {cfg.tx_sample_rate} éch/s", file=out)
    for t, o in zip(cfg.tones_hz, cfg.tx_offsets_hz):
        print(f"  ton {t / 1e6:.6f} MHz (décalage {o / 1e3:+.0f} kHz)", file=out)
    amp_on = cfg.tx_amp_enable and allow_amp
    print(f"gain VGA -x {cfg.tx_vga_gain_db} dB, amplificateur {'ACTIVÉ (-a 1)' if amp_on else 'coupé (-a 0)'}", file=out)
    out.flush()


class HackrfTx:
    """Runs `hackrf_transfer -t <file> -R ...` in a subprocess."""

    def __init__(
        self,
        cfg: RadarConfig,
        allow_amp: bool = False,
        *,
        path: Path | None = None,
        startup_wait_s: float = 1.0,
    ):
        self.cfg = cfg
        self.allow_amp = allow_amp
        self.path = path
        self.startup_wait_s = startup_wait_s
        # validates the amplifier setting early (ValueError)
        build_command(cfg, Path(path) if path is not None else Path("-"), allow_amp=allow_amp)
        self.command: list[str] | None = None
        self._proc: subprocess.Popen | None = None
        self._lines: collections.deque[str] = collections.deque(maxlen=500)
        self._reader: threading.Thread | None = None

    # ---- process lifecycle ----------------------------------------------------

    def start(self) -> None:
        """Write the tone file, start the subprocess, check it is still alive after the startup wait."""
        if self.is_alive():
            return
        self.path = write_tone_file(self.cfg, self.path)
        self.command = build_command(self.cfg, self.path, allow_amp=self.allow_amp)
        self._lines.clear()
        try:
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                bufsize=1,
                preexec_fn=_child_dies_with_parent(os.getpid()) if sys.platform.startswith("linux") else None,
            )
        except FileNotFoundError:
            raise RuntimeError(
                f"binaire introuvable : {self.command[0]!r} (installer hackrf-tools ou définir RADAR_HACKRF_BIN)"
            ) from None
        except PermissionError:
            raise RuntimeError(f"binaire non exécutable : {self.command[0]!r}") from None
        _LIVE.add(self)
        self._reader = threading.Thread(target=self._read_stderr, name="hackrf-stderr", daemon=True)
        self._reader.start()

        deadline = time.monotonic() + self.startup_wait_s
        while time.monotonic() < deadline and self._proc.poll() is None:
            time.sleep(0.05)
        if self._proc.poll() is not None:
            self._reader.join(timeout=1.0)
            raise RuntimeError(self.failure_message())

    def _read_stderr(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stderr is not None
        for line in proc.stderr:
            self._lines.append(line.rstrip("\r\n"))
        proc.stderr.close()

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def returncode(self) -> int | None:
        return None if self._proc is None else self._proc.poll()

    def stop(self, timeout: float = 2.0) -> None:
        """SIGINT, then SIGKILL after `timeout` s. A second Ctrl-C during the wait still kills it."""
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGINT)
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    pass
                except ProcessLookupError:
                    pass
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=5.0)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
            _LIVE.discard(self)
        if self._reader is not None:
            self._reader.join(timeout=2.0)

    def stderr_tail(self, n: int = 20) -> list[str]:
        lines = list(self._lines)
        return lines[-n:] if n > 0 else []

    def failure_message(self) -> str:
        tail = self.stderr_tail()
        if any(NO_BOARD_MARKER in line for line in tail):
            head = NO_BOARD_HELP
        else:
            head = f"hackrf_transfer s'est arrêté (code {self.returncode})"
        if tail:
            head += "\nfin de la sortie d'erreur :\n  " + "\n  ".join(tail)
        return head

    def __enter__(self) -> HackrfTx:
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


# ---- CLI ------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="radar tx", description="émission HackRF jusqu'à Ctrl-C (accord des organisateurs requis)")
    p.add_argument("--file", type=Path, default=None, help="fichier cs8 à écrire et émettre (défaut : ~/.cache/radar/)")
    p.add_argument("--duration", type=float, default=None, help="durée d'émission en secondes (défaut : jusqu'à Ctrl-C)")
    add_common_args(p)
    args = p.parse_args(argv)
    allow_amp = bool(args.allow_amp)
    try:
        cfg = config_from_args(args)
        cfg.validate()
    except (ValueError, OSError) as e:
        print(f"radar tx : configuration : {e}", file=sys.stderr)
        return 2
    try:
        tx = HackrfTx(cfg, allow_amp=allow_amp, path=args.file)
    except ValueError as e:
        print(f"radar tx : {e}", file=sys.stderr)
        return 1

    print_tx_banner(cfg, allow_amp)
    old_signals = install_stop_signals()
    try:
        try:
            tx.start()
        except (RuntimeError, OSError, ValueError) as e:
            print(f"radar tx : {e}", file=sys.stderr)
            return 1
        print("commande : " + " ".join(tx.command or []))
        print("émission en cours, Ctrl-C pour arrêter", flush=True)

        t_end = None if args.duration is None else time.monotonic() + args.duration
        while tx.is_alive():
            if t_end is not None and time.monotonic() >= t_end:
                break
            time.sleep(0.2)
        else:
            tx.stop()
            print(f"radar tx : {tx.failure_message()}", file=sys.stderr)
            return 1
    except KeyboardInterrupt:
        pass
    finally:
        tx.stop()
        restore_signals(old_signals)
    print("émission arrêtée")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
