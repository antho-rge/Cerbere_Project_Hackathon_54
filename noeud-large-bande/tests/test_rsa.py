import ctypes

import numpy as np
import pytest

from largebande.config import Config, TypeSource
from largebande.recepteurs.rsa import ErreurRsa, RecepteurRsa, plan_pas


class FausseApiRsa:
    def __init__(self, appareils=1, erreur_sur=None):
        self.appareils = appareils
        self.erreur_sur = erreur_sur
        self.appels = []
        self.centre = 0.0
        self.reglages = None
        self.longueur_iq = 0
        self.DEVICE_GetErrorString = self._chaine_erreur

    def _chaine_erreur(self, code):
        return b"erreur simulee"

    def __getattr__(self, nom):
        if nom.startswith("_"):
            raise AttributeError(nom)

        def fonction(*arguments):
            self.appels.append(nom)
            if nom == self.erreur_sur:
                return 12
            gestion = getattr(self, f"_{nom}", None)
            if gestion:
                gestion(*arguments)
            return 0
        return fonction

    def _DEVICE_GetAPIVersion(self, tampon):
        tampon.value = b"3.11.0047"

    def _DEVICE_Search(self, nombre, identifiants, numeros, types):
        nombre._obj.value = self.appareils
        if self.appareils:
            identifiants[0] = 0
            numeros[0].value = b"B012345"
            types[0].value = b"RSA306B"

    def _CONFIG_SetCenterFreq(self, valeur):
        self.centre = valeur.value

    def _SPECTRUM_SetSettings(self, reglages):
        self.reglages = reglages

    def _SPECTRUM_GetSettings(self, reference):
        cible = reference._obj
        if self.reglages is None:
            cible.span, cible.rbw, cible.traceLength = 40e6, 300e3, 801
            return
        cible.span, cible.rbw, cible.traceLength = self.reglages.span, self.reglages.rbw, self.reglages.traceLength
        cible.actualStartFreq = self.centre - self.reglages.span / 2
        cible.actualFreqStepSize = self.reglages.span / (self.reglages.traceLength - 1)
        cible.actualRBW = self.reglages.rbw

    def _SPECTRUM_WaitForTraceReady(self, delai, pret):
        pret._obj.value = True

    def _IQBLK_WaitForIQDataReady(self, delai, pret):
        pret._obj.value = True

    def _SPECTRUM_GetTrace(self, trace, longueur, donnees, sortie):
        valeurs = np.full(longueur.value, -95.0, dtype=np.float32)
        valeurs[longueur.value // 2] = -40.0
        ctypes.memmove(donnees, valeurs.ctypes.data, valeurs.nbytes)
        sortie._obj.value = longueur.value

    def _IQBLK_SetIQRecordLength(self, longueur):
        self.longueur_iq = longueur.value

    def _IQBLK_GetIQSampleRate(self, debit):
        debit._obj.value = 56e6

    def _IQBLK_GetIQDataDeinterleaved(self, voie_i, voie_q, sortie, demande):
        valeurs = np.linspace(-0.01, 0.01, demande.value).astype(np.float32)
        ctypes.memmove(voie_i, valeurs.ctypes.data, valeurs.nbytes)
        ctypes.memmove(voie_q, valeurs[::-1].copy().ctypes.data, valeurs.nbytes)
        sortie._obj.value = demande.value


def config_rsa():
    return Config(source=TypeSource.RSA, largeur_bin_hz=250_000)


def test_connexion_et_balayage_par_pas_de_40_mhz():
    api = FausseApiRsa()
    recepteur = RecepteurRsa(config_rsa(), api)
    assert recepteur.description == "RSA306B n° B012345"
    assert recepteur.capacites.cal_dbm == 0.0
    balayage = recepteur.balayer(((2.4e9, 2.4835e9),))
    assert api.appels.count("SPECTRUM_AcquireTrace") == 3
    assert balayage.frequences_hz.min() >= 2.4e9 and balayage.frequences_hz.max() < 2.4835e9
    assert np.all(np.diff(balayage.frequences_hz) > 0)
    assert balayage.niveaux_db.max() == pytest.approx(-40.0)
    assert api.appels.count("DEVICE_Run") == api.appels.count("DEVICE_Stop") == 3


def test_bloc_iq():
    api = FausseApiRsa()
    recepteur = RecepteurRsa(config_rsa(), api)
    bloc = recepteur.capturer_iq(2.4445e9, 14e6, 1000)
    assert len(bloc.echantillons) == 1000 and bloc.debit_hz == 56e6
    assert bloc.echantillons.dtype == np.complex64
    assert api.longueur_iq == 1000


def test_aucun_appareil():
    with pytest.raises(ErreurRsa, match="aucun RSA"):
        RecepteurRsa(config_rsa(), FausseApiRsa(appareils=0))


def test_code_erreur_traduit():
    with pytest.raises(ErreurRsa, match="DEVICE_Connect : erreur 12 \\(erreur simulee\\)"):
        RecepteurRsa(config_rsa(), FausseApiRsa(erreur_sur="DEVICE_Connect"))


def test_plan_pas():
    assert plan_pas(2.4e9, 2.4835e9, 40e6) == pytest.approx([2.41391667e9, 2.44175e9, 2.46958333e9])
    assert len(plan_pas(5.725e9, 5.875e9, 40e6)) == 4
