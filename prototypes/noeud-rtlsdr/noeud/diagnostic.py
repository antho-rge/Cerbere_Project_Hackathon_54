from __future__ import annotations

import argparse
import numpy as np

from noeud.config import TypeSource, charger
from noeud.dsp import en_db, spectre_par_trame
from noeud.sources import creer_source

SEUIL_SATURATION = 0.99
TAILLE_FFT = 1024


def mesurer_seconde(source) -> tuple[float, float, float, float]:
    echantillons = source.lire(int(source.debit_hz))
    puissance = spectre_par_trame(echantillons, TAILLE_FFT)
    moyenne = puissance.mean(axis=0)
    saturation = np.mean((np.abs(echantillons.real) >= SEUIL_SATURATION) | (np.abs(echantillons.imag) >= SEUIL_SATURATION))
    return (float(en_db(np.median(moyenne))), float(en_db(puissance.max())),
            float(20 * np.log10(np.abs(echantillons).max() + 1e-12)), float(saturation * 100))


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Plancher, crête et saturation pour choisir le gain")
    analyseur.add_argument("--source", default=TypeSource.RTLSDR.value, choices=[s.value for s in TypeSource])
    analyseur.add_argument("--freq", type=float, default=868e6)
    analyseur.add_argument("--gain", type=float, default=30.0)
    analyseur.add_argument("--ppm", type=int, default=0)
    analyseur.add_argument("--hote", default="127.0.0.1")
    analyseur.add_argument("--port", type=int, default=1234)
    analyseur.add_argument("--secondes", type=int, default=10)
    options = analyseur.parse_args()
    config = charger(None, {"source": options.source, "scan_centre_hz": options.freq, "gain_db": options.gain,
                            "ppm": options.ppm, "hote_rtltcp": options.hote, "port_rtltcp": options.port})
    source = creer_source(config)
    source.lire(int(source.debit_hz / 10))
    print(f"gain {options.gain} dB à {options.freq / 1e6:.3f} MHz")
    print("  s | plancher/bin dBFS | crête bin dBFS | crête éch. dBFS | saturés %")
    try:
        for seconde in range(options.secondes):
            plancher, crete_bin, crete, satures = mesurer_seconde(source)
            print(f"{seconde + 1:3d} | {plancher:17.1f} | {crete_bin:14.1f} | {crete:15.1f} | {satures:9.3f}")
    finally:
        source.fermer()


if __name__ == "__main__":
    principal()
