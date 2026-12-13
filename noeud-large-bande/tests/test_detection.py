import numpy as np

from largebande.detection import AnalyseurBande, Signature, classe_largeur_mhz, ecart_grille_wifi
from largebande.mesures import Balayage

RBW = 250_000.0
BRUIT = -106.0


def grille(bas: float, haut: float) -> np.ndarray:
    return np.arange(bas + RBW / 2, haut, RBW)


def balayage(frequences, t_ms, emetteurs, aleatoire) -> Balayage:
    niveaux = BRUIT + aleatoire.normal(0, 0.8, len(frequences))
    lineaire = 10 ** (niveaux / 10)
    for centre, largeur, niveau, occupation in emetteurs:
        if aleatoire.random() > occupation:
            continue
        dedans = np.abs(frequences - centre) <= largeur / 2
        lineaire[dedans] += 10 ** (niveau / 10)
    return Balayage(t_ms, frequences, 10 * np.log10(lineaire), RBW)


def analyser(emetteurs_au_temps, bas=2.4e9, haut=2.4835e9, nombre=40, graine=1):
    aleatoire = np.random.default_rng(graine)
    frequences = grille(bas, haut)
    analyseur = AnalyseurBande(2.0, 8.0, 4e6)
    analyse = None
    for rang in range(nombre):
        t = rang * 100.0
        analyse = analyseur.ajouter(balayage(frequences, t, emetteurs_au_temps(t), aleatoire))
    return analyse


def par_signature(analyse, signature):
    return [c for c in analyse.classements if c.signature is signature]


def test_calme_aucun_bloc():
    analyse = analyser(lambda t: [])
    assert analyse.classements == []
    assert abs(analyse.plancher_bin_db - BRUIT) < 2


def test_bloc_dji_continu_hors_grille():
    analyse = analyser(lambda t: [(2_429_500_000, 9e6, -80, 0.97)])
    dji = par_signature(analyse, Signature.DJI)
    assert len(dji) == 1
    bloc = dji[0].bloc
    assert abs(bloc.centre_hz - 2_429_500_000) < 0.5e6
    assert 8e6 <= bloc.largeur_hz <= 10e6
    assert bloc.occupation > 0.8
    assert 0.45 <= dji[0].confiance <= 0.75
    assert dji[0].indice == "video-continue-hors-grille"


def test_wifi_en_rafales_sur_canal_6():
    analyse = analyser(lambda t: [(2_437_000_000, 17e6, -78, 0.15)], nombre=60)
    wifi = par_signature(analyse, Signature.WIFI)
    assert len(wifi) == 1
    assert wifi[0].confiance <= 0.6
    assert wifi[0].ecart_grille_hz < 1e6
    assert not par_signature(analyse, Signature.DJI)


def test_wifi_et_dji_ensemble():
    analyse = analyser(lambda t: [(2_412_000_000, 17e6, -75, 0.2), (2_462_000_000, 17e6, -70, 0.25),
                                  (2_444_500_000, 9e6, -82, 0.97)], nombre=60)
    assert len(par_signature(analyse, Signature.DJI)) == 1
    assert len(par_signature(analyse, Signature.WIFI)) == 2


def test_sauts_de_frequence_comptes():
    canaux = [2_414_500_000, 2_444_500_000, 2_474_500_000]
    analyse = analyser(lambda t: [(canaux[int(t // 4000) % 3], 9e6, -80, 0.97)], nombre=150)
    dji = par_signature(analyse, Signature.DJI)
    assert dji and dji[0].sauts >= 2
    assert dji[0].confiance == 0.75


def test_video_analogique_58():
    analyse = analyser(lambda t: [(5_800_000_000, 6e6, -80, 1.0)], bas=5.725e9, haut=5.875e9)
    assert par_signature(analyse, Signature.VIDEO_ANALOGIQUE)


def test_bloc_etroit_ignore():
    analyse = analyser(lambda t: [(2_440_000_000, 2e6, -70, 0.5)])
    assert analyse.classements == []


def test_grilles_et_classes():
    assert classe_largeur_mhz(9e6) == 10
    assert classe_largeur_mhz(17.5e6) == 20
    assert classe_largeur_mhz(36e6) == 40
    assert ecart_grille_wifi(2_437_000_000, 20) == 0
    assert ecart_grille_wifi(2_414_500_000, 10) == 2_500_000
    assert ecart_grille_wifi(5_756_500_000, 20) == 8_500_000
    assert ecart_grille_wifi(5_795_000_000, 40) == 0
