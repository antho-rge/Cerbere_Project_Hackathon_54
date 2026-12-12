"""`pf-rsa-check`: connect to the RSA306B, sweep, print a health summary (SPEC §7.8, §10.2)."""

from __future__ import annotations

import argparse
import contextlib
import sys
import time
from pathlib import Path

import numpy as np

from pf.config import BANDS_HZ, band_key
from pf.spectrum.rsa import RUNBOOK_HINT, FakeRsaDevice, RsaError, RsaSource, TekRsaDevice

FAKE_EMITTERS = ((2.437e9, 20e6, -70.0), (5.800e9, 10e6, -60.0))


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pf-rsa-check", description="Vérifie le RSA306B : connexion, balayages, bruit.")
    p.add_argument("--fake", action="store_true", help="utiliser l'appareil simulé (aucun matériel)")
    p.add_argument("--lib-dir", type=Path, default=None, help="dossier de libRSA_API.so (défaut : $PF_RSA_LIB_DIR)")
    p.add_argument("--sweeps", type=int, default=20, help="nombre de balayages (défaut 20)")
    p.add_argument("--ref-level", type=float, default=-30.0, help="niveau de référence en dBm (défaut -30)")
    return p


def _fail(cause: str) -> int:
    print(f"ÉCHEC : {cause}", file=sys.stderr)
    if RUNBOOK_HINT not in cause:
        print(f"→ {RUNBOOK_HINT}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.sweeps < 1:
        return _fail("--sweeps doit être >= 1")
    source: RsaSource | None = None
    try:
        device = FakeRsaDevice(FAKE_EMITTERS) if args.fake else TekRsaDevice(args.lib_dir)
        source = RsaSource(device, ref_level_dbm=args.ref_level)
        print("Appareil : " + ", ".join(f"{k}={v}" for k, v in source.info.items()))
        print(
            f"Plan : {len(source.plan)} segments ("
            + ", ".join(f"{c / 1e6:.0f}" for c in source.plan)
            + f" MHz), {source.freqs_hz.size} cases de {source.bin_hz / 1e3:.0f} kHz, "
            f"RBW {source.rbw_hz / 1e3:.1f} kHz, niveau de réf. {args.ref_level:.0f} dBm"
        )
        t0 = time.monotonic()
        frames = [source.sweep() for _ in range(args.sweeps)]
        elapsed = time.monotonic() - t0
    except RsaError as e:
        return _fail(str(e))
    except Exception as e:  # noqa: BLE001 - unexpected wrapper behaviour: still no raw traceback
        return _fail(f"erreur inattendue {type(e).__name__} : {e}")
    finally:
        if source is not None:
            with contextlib.suppress(Exception):
                source.close()

    rate = len(frames) / elapsed if elapsed > 0 else float("inf")
    print(f"Balayages : {len(frames)} en {elapsed:.2f} s → {rate:.1f} balayages/s")
    if rate < 3.0:
        print("  attention : moins de 3 balayages/s (voir --window 2 / --bands de pf-detect)")
    stack = np.stack([f.power_dbm for f in frames]).astype(np.float64)
    freqs = frames[0].freqs_hz
    for lo, hi in BANDS_HZ:
        m = (freqs >= lo) & (freqs < hi)
        if m.any():
            floor = float(np.median(stack[:, m]))
            print(f"Plancher de bruit médian {band_key(lo)} ({lo / 1e6:.0f}–{hi / 1e6:.0f} MHz) : {floor:.1f} dBm/RBW")
    n_ovr = sum(f.overrange for f in frames)
    print(f"Saturation : {'OUI' if n_ovr else 'non'} ({n_ovr}/{len(frames)} balayages)")
    if n_ovr:
        print("  monter --ref-level (-20 puis -10), éloigner l'antenne du PC")
    mean_db = 10.0 * np.log10(np.mean(10.0 ** (stack / 10.0), axis=0))
    print("5 cases les plus fortes (moyenne linéaire) :")
    for i in np.argsort(mean_db)[::-1][:5]:
        print(f"  {freqs[i] / 1e6:9.3f} MHz  {mean_db[i]:7.1f} dBm")
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
