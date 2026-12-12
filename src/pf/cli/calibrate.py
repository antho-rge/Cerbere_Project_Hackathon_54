"""pf-calibrate: HTTP client of pf-fusion's calibration API, plus offline fit from a message log (SPEC §7.14)."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from pf import calibration
from pf.contract import ContractError, RsaMsg, decode
from pf.model import DEFAULT_MODELS
from pf.ui.calibration_api import MAX_SECONDS, NotEnoughSamples, point_from_messages

DEFAULT_URL = "http://127.0.0.1:8000"
HTTP_MARGIN_S = 15.0  # timeout = collection time + this margin
MAX_LOOKBACK_S = 60.0  # PointRequest.lookback_s upper bound (pf.ui.calibration_api)


class CliError(Exception):
    """Error reported to the user (French message) with exit code 1."""


def _fr(x: float | None, nd: int = 1) -> str:
    if x is None:
        return "—"
    return f"{x:.{nd}f}".replace(".", ",").replace("-", "−")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pf-calibrate", description="Calibration puissance → distance de pf-fusion.")
    p.add_argument("--url", default=DEFAULT_URL, help=f"adresse de pf-fusion (défaut : {DEFAULT_URL})")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="{add,show,reset,fit-log}")

    a = sub.add_parser("add", help="prendre un point avec le drone en stationnaire")
    a.add_argument("--ground", type=float, required=True, help="distance au sol antenne → drone (m)")
    a.add_argument("--alt", type=float, required=True, help="hauteur du drone au-dessus de l'antenne (m)")
    a.add_argument("--seconds", type=float, default=15.0, help="durée de collecte (s, défaut : 15)")
    a.add_argument("--lookback", type=float, default=0.0,
                   help="compter aussi les messages reçus jusqu'à S secondes avant la commande")

    sub.add_parser("show", help="afficher les modèles et les points")

    r = sub.add_parser("reset", help="effacer la calibration (une bande ou toutes)")
    r.add_argument("--band", choices=sorted(DEFAULT_MODELS), default=None, help="bande à effacer")

    f = sub.add_parser("fit-log", help="ajouter un point depuis un journal runs/msgs-*.jsonl, sans serveur")
    f.add_argument("log", type=Path, metavar="FICHIER.jsonl")
    f.add_argument("--ground", type=float, required=True, help="distance au sol (m)")
    f.add_argument("--alt", type=float, required=True, help="hauteur (m)")
    f.add_argument("--from", dest="t_from", required=True,
                   help="début : heure Unix (t_rx) ou HH:MM[:SS] (heure locale, jour du journal)")
    f.add_argument("--to", dest="t_to", required=True, help="fin : même format que --from")
    f.add_argument("--cal", type=Path, default=Path("runs/calibration.json"), help="fichier de calibration")
    return p


# --- HTTP -------------------------------------------------------------------------------------


def _request(url: str, method: str = "GET", body: dict | None = None, timeout: float = 10.0) -> dict[str, Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8"))
            msg = detail.get("error") or detail.get("detail") or detail
        except (ValueError, AttributeError):
            msg = e.reason
        raise CliError(f"pf-fusion a refusé ({e.code}) : {msg}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        reason = getattr(e, "reason", e)
        raise CliError(f"pf-fusion injoignable à {url} ({reason}). Est-il lancé ?") from e
    except ValueError as e:
        raise CliError(f"réponse illisible de {url}") from e


def _base(url: str) -> str:
    return url.rstrip("/")


def _print_model(out: TextIO, band: str, model: dict[str, Any], points: list[dict] | None) -> None:
    source = model.get("source")
    origin = {"calibrated": "calibré", "default": "défaut"}.get(source, source) if source else None
    fit = model.get("fit")
    extra = ", ".join(x for x in (origin, fit if fit and fit != "default" else None) if x)
    line = (
        f"{band} : P0 = {_fr(model.get('p0_dbm'))} dBm à {_fr(model.get('d0_m'), 0)} m, "
        f"n = {_fr(model.get('n'), 2)}, σ = {_fr(model.get('sigma_db'))} dB"
    )
    if extra:
        line += f" ({extra})"
    if points is not None:
        line += f", {len(points)} point(s)"
    print(line, file=out)
    for p in points or []:
        print(
            f"    {_fr(p['range_m'])} m : {_fr(p['p_dbm'])} dBm ± {_fr(p['p_std_db'])} dB "
            f"({p['n_samples']} mesures, {time.strftime('%H:%M:%S', time.localtime(p['t']))})",
            file=out,
        )


def cmd_show(args: argparse.Namespace, out: TextIO) -> int:
    data = _request(f"{_base(args.url)}/api/calibration")
    print(f"Fichier : {data.get('path', '?')}", file=out)
    for band, entry in sorted(data.get("bands", {}).items()):
        _print_model(out, band, entry.get("model", {}), entry.get("points", []))
    return 0


def cmd_add(args: argparse.Namespace, out: TextIO) -> int:
    _check_distances(args.ground, args.alt)
    _check_duration("--seconds", args.seconds, MAX_SECONDS)
    _check_duration("--lookback", args.lookback, MAX_LOOKBACK_S)
    rng = calibration.slant_range(args.ground, args.alt)
    print(f"Collecte pendant {_fr(args.seconds, 0)} s, distance oblique {_fr(rng)} m… garder le drone immobile.",
          file=out, flush=True)
    data = _request(
        f"{_base(args.url)}/api/calibration/point",
        "POST",
        {"ground_m": args.ground, "alt_m": args.alt, "seconds": args.seconds, "lookback_s": args.lookback},
        timeout=args.seconds + HTTP_MARGIN_S,
    )
    pt = data["point"]
    print(
        f"Point ajouté ({data['band']}) : {_fr(pt['range_m'])} m, {_fr(pt['p_dbm'])} dBm "
        f"± {_fr(pt['p_std_db'])} dB sur {pt['n_samples']} mesures.",
        file=out,
    )
    _print_model(out, data["band"], data["model"], None)
    return 0


def cmd_reset(args: argparse.Namespace, out: TextIO) -> int:
    body = {} if args.band is None else {"band": args.band}
    _request(f"{_base(args.url)}/api/calibration/reset", "POST", body)
    print("Calibration effacée" + (f" pour la bande {args.band}." if args.band else " (toutes les bandes)."), file=out)
    return 0


# --- fit-log ----------------------------------------------------------------------------------


def read_log(path: Path) -> list[tuple[float, RsaMsg]]:
    """All rsa messages of a pf-fusion message log, as (t_rx, msg). Bad lines are skipped."""
    out: list[tuple[float, RsaMsg]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        raise CliError(f"journal illisible : {path} ({e})") from e
    for line in lines:
        try:
            rec = json.loads(line)
            t_rx = float(rec["t_rx"])
            raw = rec["raw"]
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(raw, str):
            continue
        for part in raw.split("\n"):
            if not part.strip():
                continue
            try:
                msg = decode(part)
            except ContractError:
                continue
            if isinstance(msg, RsaMsg):
                out.append((t_rx, msg))
    return out


def parse_time(text: str, ref_t: float | None) -> float:
    """Unix time, or HH:MM[:SS] local time on the day of ref_t (the log's first message)."""
    try:
        val = float(text)
    except ValueError:
        pass
    else:
        if not math.isfinite(val):
            raise CliError(f"heure invalide : {text!r} (attendu : heure Unix ou HH:MM:SS)")
        return val
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            hms = datetime.strptime(text, fmt)
        except ValueError:
            continue
        day = datetime.fromtimestamp(ref_t if ref_t is not None else time.time())
        return day.replace(hour=hms.hour, minute=hms.minute, second=hms.second, microsecond=0).timestamp()
    raise CliError(f"heure invalide : {text!r} (attendu : heure Unix ou HH:MM:SS)")


def _check_distances(ground: float, alt: float) -> None:
    """Same rule as the HTTP API (422): finite, non-negative, and not both zero."""
    for name, v in (("--ground", ground), ("--alt", alt)):
        if not math.isfinite(v) or v < 0:
            raise CliError(f"distance invalide : {name} {v} (il faut un nombre de mètres ≥ 0)")
    if ground == 0 and alt == 0:
        raise CliError("distance nulle : --ground et --alt valent 0")


def _check_duration(name: str, v: float, vmax: float) -> None:
    """Same bounds as the HTTP API's PointRequest, checked before sending anything."""
    if not math.isfinite(v) or not 0 <= v <= vmax:
        raise CliError(f"durée invalide : {name} {v} (il faut un nombre de secondes entre 0 et {vmax:g})")


def cmd_fit_log(args: argparse.Namespace, out: TextIO) -> int:
    _check_distances(args.ground, args.alt)
    msgs = read_log(args.log)
    ref = msgs[0][0] if msgs else None
    t0, t1 = parse_time(args.t_from, ref), parse_time(args.t_to, ref)
    if t1 < t0:
        raise CliError("--to est avant --from")
    window = [(t, m) for t, m in msgs if t0 <= t <= t1]
    try:
        band, point = point_from_messages(window, args.ground, args.alt)
    except NotEnoughSamples as e:
        raise CliError(f"pas assez de mesures dans l'intervalle : {e}") from e
    try:
        model = calibration.add_point(args.cal, band, point)
    except (ValueError, OSError) as e:
        raise CliError(f"impossible d'ajouter le point : {e}") from e
    print(
        f"Point ajouté ({band}) dans {args.cal} : {_fr(point.range_m)} m, {_fr(point.p_dbm)} dBm "
        f"± {_fr(point.p_std_db)} dB sur {point.n_samples} mesures.",
        file=out,
    )
    _print_model(out, band, {"p0_dbm": model.p0_dbm, "n": model.n, "d0_m": model.d0_m,
                             "sigma_db": model.sigma_db}, None)
    print("pf-fusion recharge le fichier tout seul s'il tourne.", file=out)
    return 0


COMMANDS = {"add": cmd_add, "show": cmd_show, "reset": cmd_reset, "fit-log": cmd_fit_log}


def main(argv: list[str] | None = None, out: TextIO | None = None) -> int:
    args = build_parser().parse_args(argv)
    out = out or sys.stdout
    try:
        return COMMANDS[args.cmd](args, out)
    except CliError as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrompu.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
