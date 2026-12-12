"""`radar listen`: receive UDP datagrams, print each line, optionally validate radar messages."""

from __future__ import annotations

import argparse
import io
import os
import socket
import sys
import time

from radar.messages import parse, validate


def silence_stdout() -> None:
    """After a BrokenPipeError (reader gone, e.g. `| grep -m1`), point stdout at /dev/null
    so that the interpreter's exit-time flush does not raise again."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError, AttributeError, io.UnsupportedOperation):
        pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="radar listen", description="Écoute et affiche (ou valide) les messages UDP.")
    p.add_argument("--port", type=int, default=5005, help="port UDP d'écoute (défaut : 5005)")
    p.add_argument("--bind", default="0.0.0.0", help="adresse d'écoute (défaut : 0.0.0.0)")
    p.add_argument("--count", type=int, default=None, metavar="N", help="s'arrête après N datagrammes")
    p.add_argument("--timeout", type=float, default=None, metavar="S", help="s'arrête après S secondes")
    p.add_argument("--validate", action="store_true",
                   help="vérifie les messages src:\"radar\" (code 1 si l'un est invalide)")
    return p


def check_datagram(data: bytes) -> str | None:
    """Return an error string if data is an invalid radar message, None otherwise (non-radar: None)."""
    try:
        msg = parse(data)
    except (ValueError, UnicodeDecodeError) as e:
        return f"JSON illisible ({e})"
    if msg.get("src") != "radar":
        return None
    if not data.endswith(b"\n") or data.count(b"\n") != 1:
        return "un message par datagramme, terminé par \\n"
    try:
        validate(msg)
    except ValueError as e:
        return str(e)
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((args.bind, args.port))
    except OSError as e:
        print(f"radar listen : impossible d'écouter sur {args.bind}:{args.port} ({e})", file=sys.stderr)
        sock.close()
        return 2
    print(f"radar listen : écoute sur {args.bind}:{sock.getsockname()[1]}", file=sys.stderr)
    deadline = None if args.timeout is None else time.monotonic() + args.timeout
    received = invalid = 0
    try:
        while args.count is None or received < args.count:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print(f"radar listen : délai de {args.timeout:g} s écoulé", file=sys.stderr)
                    break
                sock.settimeout(remaining)
            try:
                data, _addr = sock.recvfrom(65536)
            except socket.timeout:
                continue
            received += 1
            sys.stdout.write(data.decode("utf-8", errors="replace").rstrip("\n") + "\n")
            sys.stdout.flush()
            if args.validate:
                err = check_datagram(data)
                if err is not None:
                    invalid += 1
                    print(f"radar listen : message invalide : {err}", file=sys.stderr)
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:  # stdout reader exited (`radar listen | grep -m1 …`): clean stop
        silence_stdout()
    finally:
        sock.close()
    print(f"radar listen : {received} message(s) reçu(s), {invalid} invalide(s)", file=sys.stderr)
    return 1 if invalid else 0
