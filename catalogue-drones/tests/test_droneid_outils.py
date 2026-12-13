import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from droneid_outils.__main__ import main
from droneid_outils.iq import ajouter_bruit, decaler, ecrire_cf32, lire_iq, puissance_rafales, quantifier, reechantillonner


def test_cs8_vers_cf32(tmp_path):
    brut = np.array([127, -127, 0, 64], dtype=np.int8)
    chemin = tmp_path / "capture.cs8"
    brut.tofile(chemin)
    echantillons = lire_iq(chemin, "cs8")
    assert np.allclose(echantillons, [1 - 1j, 64 / 127 * 1j])


def test_aller_retour_cf32(tmp_path):
    echantillons = (np.arange(8) + 1j * np.arange(8)).astype(np.complex64)
    chemin = tmp_path / "x.cf32"
    ecrire_cf32(echantillons, chemin)
    assert np.array_equal(lire_iq(chemin, "cf32"), echantillons)


def test_decalage_ramene_une_raie_au_centre():
    debit = 1e6
    temps = np.arange(4096) / debit
    raie = np.exp(2j * np.pi * 100e3 * temps).astype(np.complex64)
    centree = decaler(raie, 100e3, debit)
    assert np.allclose(centree, centree[0], atol=1e-3)


def test_reechantillonnage_50_vers_20():
    assert len(reechantillonner(np.ones(5000, dtype=np.complex64), 50e6, 20e6)) == 2000


def test_quantification_8_bits_borne_et_discrete():
    echantillons = (np.random.default_rng(1).normal(size=1000) * (1 + 1j)).astype(np.complex64)
    quantifies = quantifier(echantillons, 8, -6)
    assert np.max(np.abs(quantifies.real)) <= 1
    assert len(np.unique(np.round(quantifies.real * 127))) <= 255


def test_bruit_au_snr_demande():
    signal = np.ones(200000, dtype=np.complex64)
    bruite = ajouter_bruit(signal, 10.0)
    bruit = bruite - signal
    assert 10 * np.log10(puissance_rafales(signal) / np.mean(np.abs(bruit) ** 2)) == pytest.approx(10.0, abs=0.2)


def test_ligne_de_commande_degrader(tmp_path):
    entree = tmp_path / "e.cf32"
    ecrire_cf32(np.ones(5000, dtype=np.complex64), entree)
    sortie = tmp_path / "s.cf32"
    assert main(["degrader", str(entree), str(sortie), "--debit-cible", "20e6", "--bits", "8"]) == 0
    assert len(lire_iq(sortie, "cf32")) == 2000
