import numpy as np
import pytest

from noeud.config import Config, ScenarioSynthetique
from noeud.dsp import Decimateur, PlancherBruit, en_db, extraire_rafales, frequences_bins, puissance_bande, spectre_par_trame
from noeud.horloge import Horloge
from noeud.moteur import Moteur, plan_accords
from noeud.signature import Indice, Signature
from noeud.sources import SourceSynthetique

DEBIT = 2_400_000
TAILLE_FFT = 1024


def balayer(scenario: ScenarioSynthetique, tours: int, graine: int = 7) -> list[dict]:
    config = Config(temps_reel=False, graine=graine, scenario=scenario)
    messages: list[dict] = []
    moteur = Moteur(config, lambda: SourceSynthetique(config), messages.append, Horloge())
    moteur._assurer_source()
    for _ in range(tours):
        moteur._balayer(moteur.tache_courante())
    return messages


def test_puissance_d_une_porteuse_en_dbfs():
    temps = np.arange(64 * TAILLE_FFT) / DEBIT
    amplitude = 10 ** (-20 / 20)
    signal = (amplitude * np.exp(2j * np.pi * 300e3 * temps)).astype(np.complex64)
    puissance = spectre_par_trame(signal, TAILLE_FFT)
    frequences = frequences_bins(0.0, DEBIT, TAILLE_FFT)
    bande = puissance_bande(puissance, frequences, 250e3, 350e3)
    assert en_db(bande.mean()) == pytest.approx(-20.0, abs=0.3)


def test_bruit_blanc_reparti_sur_tous_les_bins():
    generateur = np.random.default_rng(0)
    bruit = (generateur.standard_normal(256 * TAILLE_FFT) + 1j * generateur.standard_normal(256 * TAILLE_FFT)) * 0.01
    puissance = spectre_par_trame(bruit.astype(np.complex64), TAILLE_FFT)
    assert en_db(puissance.sum(axis=1).mean()) == pytest.approx(en_db(2e-4), abs=0.3)


def test_rafale_extraite_avec_duree_et_largeur():
    canaux = np.ones((100, 40))
    canaux[20:41, 10:30] = 100.0
    plancher = PlancherBruit().mettre_a_jour(0.0, canaux)
    frequences = 868e6 + np.arange(40) * 25e3
    rafales = extraire_rafales(canaux, plancher, 8.0, frequences, 25e3, 0.5, 1000.0)
    assert len(rafales) == 1
    rafale = rafales[0]
    assert rafale.duree_ms == pytest.approx(10.5)
    assert rafale.largeur_hz == pytest.approx(500e3)
    assert rafale.t_ms == pytest.approx(1010.0)
    assert rafale.snr_db > 19
    assert not rafale.tronquee


def test_plancher_adaptatif_descend_vite_monte_lentement():
    plancher = PlancherBruit()
    plancher.mettre_a_jour(1.0, np.full((10, 4), 10.0))
    apres_baisse = plancher.mettre_a_jour(1.0, np.full((10, 4), 1.0))
    assert np.all(apres_baisse < 6)
    apres_hausse = plancher.mettre_a_jour(1.0, np.full((10, 4), 100.0))
    assert np.all(apres_hausse < 12)


def test_plan_accords_couvre_la_bande_de_saut():
    accords = plan_accords(866.5e6, 7e6, DEBIT)
    utile = DEBIT * 0.8
    assert len(accords) == 4
    assert accords[0] - utile / 2 == pytest.approx(863e6)
    assert accords[-1] + utile / 2 == pytest.approx(870e6)


def test_elrs_synthetique_detecte_comme_saut_de_frequence():
    detections = [m for m in balayer(ScenarioSynthetique.ELRS, 15) if m["type"] == "detection"]
    elrs = [d for d in detections if d["signature"] == "elrs"]
    assert elrs, detections
    meilleure = max(elrs, key=lambda d: d["channels"])
    assert meilleure["hopping"] is True
    assert meilleure["channels"] >= 5
    assert meilleure["snrDb"] > 15
    assert 863e6 <= meilleure["freqHz"] <= 870e6
    assert 7.0 <= meilleure["burstMs"] <= 11.0
    assert 9.0 <= meilleure["periodMs"] <= 11.0


def test_bande_calme_ne_declenche_rien():
    messages = balayer(ScenarioSynthetique.CALME, 15)
    assert not [m for m in messages if m["type"] == "detection"]
    assert [m for m in messages if m["type"] == "spectrum"]


def test_balise_vue_comme_porteuse_fixe():
    detections = [m for m in balayer(ScenarioSynthetique.BALISE, 8) if m["type"] == "detection"]
    assert detections
    assert all(d["signature"] == Signature.INCONNUE.value for d in detections)
    assert any(d["hint"] == Indice.PORTEUSE.value and abs(d["freqHz"] - 868.3e6) < 30e3 for d in detections)


def test_decimateur_ramene_la_frequence_cible_en_bande_de_base():
    temps = np.arange(48_000) / DEBIT
    signal = np.exp(2j * np.pi * 600e3 * temps).astype(np.complex64)
    decimateur = Decimateur(DEBIT, 600e3, 4)
    sortie = np.concatenate([decimateur.traiter(signal[:20_000]), decimateur.traiter(signal[20_000:])])
    assert len(sortie) == 12_000
    stable = sortie[200:]
    assert np.abs(np.angle(stable[1:] * np.conj(stable[:-1]))).max() < 0.01
    assert np.abs(stable).mean() == pytest.approx(1.0, abs=0.05)
