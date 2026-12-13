import numpy as np

from largebande.config import Config
from largebande.recepteurs.hackrf import (
    AssembleurBalayages,
    analyser_ligne,
    assembler_texte,
    commande_sweep,
    commande_transfer,
    plages_en_mhz,
)

LIGNE_DOC = "2019-01-03, 11:57:34.967805, 2400000000, 2405000000, 1000000.00, 20, -64.72, -63.36, -60.91, -62.33, -65.18"


def ligne(bas_mhz: float, niveaux: list[float], heure: str = "10:00:00.000000", largeur_hz: int = 1_000_000) -> str:
    bas = int(bas_mhz * 1e6)
    haut = bas + largeur_hz * len(niveaux)
    valeurs = ", ".join(f"{v:.2f}" for v in niveaux)
    return f"2026-12-12, {heure}, {bas}, {haut}, {largeur_hz:.2f}, 8192, {valeurs}\r\n"


def test_ligne_documentee():
    resultat = analyser_ligne(LIGNE_DOC)
    assert resultat.bas_hz == 2_400_000_000
    assert resultat.haut_hz == 2_405_000_000
    assert resultat.largeur_bin_hz == 1_000_000
    assert resultat.nombre_echantillons == 20
    assert resultat.niveaux_db == (-64.72, -63.36, -60.91, -62.33, -65.18)
    assert np.allclose(resultat.frequences(), [2_400_500_000, 2_401_500_000, 2_402_500_000, 2_403_500_000,
                                               2_404_500_000])


def test_lignes_invalides_ignorees():
    assert analyser_ligne("") is None
    assert analyser_ligne("call hackrf_sample_rate_set(20.000 MHz)") is None
    assert analyser_ligne("2026-12-12, 10:00:00.0, abc, 2405000000, 1000000, 20, -60") is None
    assert analyser_ligne("2026-12-12, 10:00:00.0, 2400000000, 2405000000, 1000000, 20, -nan, -60") is None


def test_fin_de_ligne_windows():
    assert analyser_ligne(ligne(2400, [-70.0, -71.0])).niveaux_db == (-70.0, -71.0)


def test_assemblage_lignes_entrelacees():
    texte = [
        ligne(2400, [-70] * 5), ligne(2410, [-71] * 5), ligne(2405, [-72] * 5), ligne(2415, [-73] * 5),
        ligne(2400, [-60] * 5, "10:00:00.050000"), ligne(2410, [-61] * 5), ligne(2405, [-62] * 5),
        ligne(2415, [-63] * 5),
    ]
    balayages = assembler_texte(texte)
    assert len(balayages) == 2
    premier = balayages[0]
    assert len(premier.frequences_hz) == 20
    assert np.all(np.diff(premier.frequences_hz) > 0)
    assert premier.niveaux_db[0] == -70 and premier.niveaux_db[5] == -72 and premier.niveaux_db[10] == -71
    assert balayages[1].niveaux_db[0] == -60


def test_assembleur_rend_un_balayage_quand_le_debut_revient():
    assembleur = AssembleurBalayages()
    assert assembleur.ajouter(analyser_ligne(ligne(2400, [-70] * 5))) is None
    assert assembleur.ajouter(analyser_ligne(ligne(2405, [-70] * 5))) is None
    complet = assembleur.ajouter(analyser_ligne(ligne(2400, [-50] * 5)))
    assert complet is not None and len(complet.niveaux_db) == 10


def test_deux_plages_dans_un_balayage():
    texte = [ligne(2400, [-70] * 5), ligne(5725, [-80] * 5), ligne(2400, [-70] * 5)]
    balayages = assembler_texte(texte)
    assert balayages[0].frequences_hz.min() < 2.41e9 and balayages[0].frequences_hz.max() > 5.7e9


def test_commandes():
    config = Config(hackrf_lna_db=32, hackrf_vga_db=16)
    commande = commande_sweep("hackrf_sweep", ((2.4e9, 2.4835e9), (5.725e9, 5.875e9)), config)
    assert commande[:5] == ["hackrf_sweep", "-f", "2400:2484", "-f", "5725:5875"]
    assert commande[commande.index("-w") + 1] == "250000"
    assert commande[commande.index("-l") + 1] == "32"
    assert commande[commande.index("-a") + 1] == "0"
    transfert = commande_transfer("hackrf_transfer", 2.4445e9, 20e6, 40000, config)
    assert transfert[1:3] == ["-r", "-"] and "-n" in transfert
    assert plages_en_mhz(((2_400_500_000.0, 2_483_500_000.0),)) == [(2400, 2484)]
    unique = commande_sweep("hackrf_sweep", ((2.4e9, 2.4835e9), (5.725e9, 5.875e9)), Config(hackrf_plage_unique=True))
    assert unique[1:4] == ["-f", "2400:5875", "-w"]
