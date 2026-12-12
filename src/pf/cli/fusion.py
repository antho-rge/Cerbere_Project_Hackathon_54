"""pf-fusion: listen to the contract over UDP, fuse, serve the dashboard (SPEC §7.13, §7.14)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any, TextIO

import uvicorn
from fastapi import FastAPI

from pf import calibration
from pf.config import PORT_CONTRACT, PORT_HTTP, PORT_TELEMETRY
from pf.fusion.tracker import FusionConfig, FusionEngine, FusionState, state_to_dict
from pf.ui.calibration_api import make_router
from pf.ui.server import ServerConfig, create_app

log = logging.getLogger("pf.fusion")

STATUS_PERIOD_S = 1.0
CAL_POLL_S = 1.0

VERDICT_TEXT = {
    "none": "RAS",
    "passive": "DRONE DÉTECTÉ (passif)",
    "radar_only": "cible mobile radar (non confirmée)",
    "confirmed": "DRONE CONFIRMÉ (passif + radar)",
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pf-fusion", description="Fusion passif + radar et tableau de bord web.")
    p.add_argument("--bind", default="0.0.0.0", help="adresse d'écoute UDP du contrat (défaut : 0.0.0.0)")
    p.add_argument("--port", type=int, default=PORT_CONTRACT, help="port UDP du contrat (défaut : 5005)")
    p.add_argument("--telemetry-port", type=int, default=PORT_TELEMETRY, help="port UDP annexe (défaut : 5006)")
    p.add_argument("--http-port", type=int, default=PORT_HTTP, help="port HTTP du tableau de bord (défaut : 8000)")
    p.add_argument("--http-host", default="127.0.0.1", help="adresse HTTP (défaut : 127.0.0.1)")
    p.add_argument("--cal", type=Path, default=Path("runs/calibration.json"), help="fichier de calibration")
    p.add_argument("--log-dir", type=Path, default=Path("runs"), help="dossier du journal des messages")
    p.add_argument("--no-log", action="store_true", help="ne pas journaliser les messages reçus")
    p.add_argument("--use-msg-time", action="store_true", help="filtrer sur le champ t des messages")
    p.add_argument("--radar-v-sign", type=float, default=1.0, choices=(1.0, -1.0),
                   help="−1 si la chaîne radar compte la vitesse dans l'autre sens")
    p.add_argument("--no-http", action="store_true", help="UDP et console seulement, sans serveur web")
    p.add_argument("--max-seconds", type=float, default=None, help="arrêt automatique après S secondes")
    return p


def _fr(x: float, nd: int = 0) -> str:
    return f"{x:.{nd}f}".replace(".", ",").replace("-", "−")


def status_line(state: FusionState) -> str:
    """One console line: time, verdict, range ± σ, velocity, source ages."""
    parts = [time.strftime("%H:%M:%S", time.localtime(state.t)), VERDICT_TEXT.get(state.verdict, state.verdict)]
    if state.range_m is not None:
        rng = f"{_fr(state.range_m)} m"
        if state.range_sigma_m is not None:
            rng += f" ± {_fr(state.range_sigma_m)} m"
        if state.status == "coasting":
            rng += " (sans mesure récente)"
        parts.append(rng)
    if state.v_radial_mps is not None:
        v = f"v {_fr(state.v_radial_mps, 1)} m/s"
        if state.approaching:
            v += " en approche"
            if state.eta_s is not None:
                v += f", arrivée ≈ {_fr(state.eta_s)} s"
        elif state.approaching is False:
            v += " s'éloigne"
        parts.append(v)
    ages = []
    for src, label in (("rsa", "passif"), ("radar", "radar")):
        h = state.health.get(src)
        age = None if h is None else h.age_s
        ages.append(f"{label} {'—' if age is None else _fr(age, 1) + ' s'}")
    parts.append(" ".join(ages))
    return " | ".join(parts)


def build(args: argparse.Namespace) -> tuple[FusionEngine, ServerConfig, FastAPI]:
    """Engine + server config + app (with the calibration router), without starting anything."""
    engine = FusionEngine(FusionConfig(radar_v_sign=args.radar_v_sign), models=calibration.load(args.cal))
    cfg = ServerConfig(
        bind=args.bind,
        port=args.port,
        telemetry_port=args.telemetry_port,
        http_host=args.http_host,
        http_port=args.http_port,
        log_dir=None if args.no_log else args.log_dir,
        use_msg_time=args.use_msg_time,
    )
    app = create_app(engine, cfg, state_to_dict=state_to_dict, extra_routers=[make_router(args.cal)])
    return engine, cfg, app


def _mtime(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


class CalWatcher:
    """Reload the calibration into the engine when the file's modification time changes."""

    def __init__(self, engine: FusionEngine, path: Path) -> None:
        self.engine = engine
        self.path = path
        self.mtime = _mtime(path)
        self.reloads = 0

    def poll(self) -> bool:
        m = _mtime(self.path)
        if m == self.mtime:
            return False
        self.mtime = m
        self.engine.set_models(calibration.load(self.path))
        self.reloads += 1
        return True


class _Server(uvicorn.Server):
    """uvicorn server whose signals are handled by pf-fusion (clean stop of every task)."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


def _say(out: TextIO, text: str) -> None:
    print(text, file=out, flush=True)


async def _console(engine: FusionEngine, watcher: CalWatcher, out: TextIO) -> None:
    while True:
        await asyncio.sleep(STATUS_PERIOD_S)
        try:
            if watcher.poll():
                _say(out, f"Calibration rechargée : {watcher.path}")
            _say(out, status_line(engine.state(time.time())))
        except Exception:
            log.exception("console status failed")


async def run(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    engine, cfg, app = build(args)
    watcher = CalWatcher(engine, args.cal)
    stop = asyncio.Event()
    server: _Server | None = None

    def on_signal() -> None:
        if server is not None:
            if server.should_exit:
                server.force_exit = True
            server.should_exit = True
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
            loop.add_signal_handler(sig, on_signal)
    if args.max_seconds is not None:
        loop.call_later(args.max_seconds, on_signal)

    tasks: list[asyncio.Task[Any]] = []
    try:
        if args.no_http:
            async with app.router.lifespan_context(app):
                _announce(app, cfg, args, None, out)
                tasks.append(asyncio.create_task(_console(engine, watcher, out)))
                await stop.wait()
        else:
            server = _Server(uvicorn.Config(app, host=cfg.http_host, port=cfg.http_port, log_level="warning"))
            serve_task = asyncio.create_task(server.serve())
            while not server.started and not serve_task.done():
                await asyncio.sleep(0.02)
            if serve_task.done():
                serve_task.result()  # re-raise a start-up error
                _say(out, "Erreur : le serveur web n'a pas démarré.")
                return 1
            http_port = server.servers[0].sockets[0].getsockname()[1]
            _announce(app, cfg, args, http_port, out)
            tasks.append(asyncio.create_task(_console(engine, watcher, out)))
            await serve_task
    except OSError as e:
        _say(out, f"Erreur : impossible d'ouvrir un port ({e}).")
        return 1
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
                loop.remove_signal_handler(sig)
    _say(out, "pf-fusion arrêté.")
    return 0


def _announce(app: FastAPI, cfg: ServerConfig, args: argparse.Namespace, http_port: int | None, out: TextIO) -> None:
    if http_port is not None:
        host = "localhost" if cfg.http_host in ("127.0.0.1", "0.0.0.0", "::") else cfg.http_host
        _say(out, f"Tableau de bord : http://{host}:{http_port}/")
    else:
        _say(out, "Serveur web désactivé (--no-http).")
    _say(out, f"Écoute UDP : contrat {cfg.bind}:{app.state.udp_port}, annexe 127.0.0.1:{app.state.telemetry_port}")
    _say(out, f"Calibration : {args.cal}" + ("" if args.cal.exists() else " (absente : modèles par défaut)"))
    if app.state.log_path is not None:
        _say(out, f"Journal : {app.state.log_path}")
    _say(out, "Ctrl+C pour arrêter.")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
