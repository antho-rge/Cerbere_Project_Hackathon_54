import numpy as np

from largebande.config import Config, TypeSource
from largebande.mesures import Balayage
from largebande.recepteurs.rejeu import RecepteurRejeu, balayage_depuis_json, balayage_en_json


def exemple():
    frequences = np.concatenate([np.arange(2.4e9 + 125e3, 2.4835e9, 250e3), np.arange(5.725e9 + 125e3, 5.875e9, 250e3)])
    return Balayage(1000.0, frequences, np.linspace(-100, -60, len(frequences)), 250e3)


def test_aller_retour_jsonl():
    original = exemple()
    relu = balayage_depuis_json(balayage_en_json(original))
    assert np.allclose(relu.frequences_hz, original.frequences_hz)
    assert np.allclose(relu.niveaux_db, original.niveaux_db, atol=0.06)


def test_rejeu_csv_hackrf_sweep(tmp_path):
    chemin = tmp_path / "capture.csv"
    lignes = []
    for seconde in range(3):
        for bas in (2400, 2405):
            lignes.append(f"2026-12-12, 10:00:0{seconde}.000000, {bas * 1000000}, {(bas + 5) * 1000000}, 1000000.00, 8192, "
                          + ", ".join(["-70.0"] * 5))
    chemin.write_text("\n".join(lignes), encoding="utf-8")
    recepteur = RecepteurRejeu(Config(source=TypeSource.REJEU, fichier_rejeu=str(chemin), rejeu_rapide=True,
                                      rejeu_en_boucle=False))
    premiers = [recepteur.balayer(((2.4e9, 2.5e9),)) for _ in range(3)]
    assert all(len(b.niveaux_db) == 10 for b in premiers)
    try:
        recepteur.balayer(((2.4e9, 2.5e9),))
        assert False
    except EOFError:
        pass
