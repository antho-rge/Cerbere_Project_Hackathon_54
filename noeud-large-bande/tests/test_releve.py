import numpy as np

from largebande.recepteurs.synthetique import gain_antenne_db
from largebande.releve import CollecteurReleve, estimer_relevement


def tour(vrai_deg, bruit_db=1.0, debut=0.0, couverture=360.0, graine=3):
    aleatoire = np.random.default_rng(graine)
    azimuts = (debut + np.arange(0, couverture, 1.5)) % 360
    niveaux = [-50 + gain_antenne_db(a - vrai_deg) + aleatoire.normal(0, bruit_db) for a in azimuts]
    return azimuts, niveaux


def test_relevement_milieu_des_points_a_moins_3_db():
    for vrai in (0, 60, 181, 350):
        resultat = estimer_relevement(*tour(vrai))
        ecart = abs((resultat.azimut_deg - vrai + 180) % 360 - 180)
        assert ecart < 8, (vrai, resultat)
        assert 40 < resultat.largeur_3db_deg < 80
        assert resultat.sigma_deg >= 5


def test_tour_incomplet_refuse():
    assert estimer_relevement(*tour(60, couverture=150)) is None


def test_signal_plat_refuse():
    azimuts = np.arange(0, 360, 2.0)
    assert estimer_relevement(azimuts, -60 + np.random.default_rng(1).normal(0, 0.5, len(azimuts))) is None


def test_collecteur_associe_cap_et_amplitude():
    collecteur = CollecteurReleve()
    for rang in range(400):
        t = rang * 100.0
        collecteur.ajouter_pose(t, rang * 1.0)
    niveaux = [-50 + gain_antenne_db(rang * 1.0 - 120) for rang in range(400)]
    collecteur.ajouter_amplitude(0.0, 100.0, niveaux, 2.4445e9)
    resultat = collecteur.tenter()
    assert resultat is not None
    assert abs(resultat.azimut_deg - 120) < 6
    assert collecteur.etat()[0] == 0
