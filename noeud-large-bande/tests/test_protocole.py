import json
import math

import pytest

from largebande import protocole
from largebande.client import capacites
from largebande.config import Config, TypeSource
from largebande.detection import Bloc, classer_bloc
from largebande.mesures import reduire, reduire_max
from largebande.protocole import MessageInvalide

import numpy as np


def test_hello_sdr_wide_avec_caps_exactes():
    config = Config(source=TypeSource.HACKRF, apparie="n-91bc", antenne_type="directive", antenne_gain_dbi=9,
                    antenne_ouverture_deg=60, antenne_avant_arriere_db=15)
    message = json.loads(protocole.encoder(protocole.hello("n-hk01", "HackRF", "n-91bc", capacites(config))))
    assert message["kind"] == "sdr"
    assert message["agentClass"] == "sdr-wide"
    assert message["pairedWith"] == "n-91bc"
    caps = message["caps"]
    assert caps["sdr"] == "hackrf" and caps["fMinHz"] == 1_000_000 and caps["fMaxHz"] == 6_000_000_000
    assert caps["maxRateHz"] == 20_000_000 and caps["iq"] is True and caps["calDbm"] is None
    assert caps["antenna"] == {"kind": "directive", "gainDbi": 9, "beamwidthDeg": 60, "frontBackDb": 15}
    assert caps["radios"] == ["sdr"]
    assert caps["bandsHz"] == [[2_400_000_000, 2_483_500_000], [5_725_000_000, 5_875_000_000]]


def test_caps_rsa_etalonne_en_dbm():
    caps = capacites(Config(source=TypeSource.RSA))
    assert caps["sdr"] == "rsa306b" and caps["calDbm"] == 0.0 and caps["maxRateHz"] == 40_000_000
    assert caps["fMaxHz"] == 6_200_000_000 and caps["iqFormat"] == "cs16"


def test_hello_sans_appariement():
    assert "pairedWith" not in protocole.hello("n-1", "x", None, {})


def test_spectre_reduit_a_quelques_centaines_de_points():
    frequences = np.arange(5.725e9, 5.875e9, 250e3)
    niveaux = np.full(len(frequences), -100.0)
    _, moyenne = reduire(frequences, niveaux, 300)
    maxi = reduire_max(niveaux, 300)
    assert len(moyenne) <= 300 and len(maxi) == len(moyenne)
    reperes = [{"freqHz": 5_800_000_000, "bwHz": 18_000_000, "label": "dji"}]
    message = protocole.spectre("n-1", 1, 5.725e9, 5.875e9, moyenne + 0.2, -100, maxi, 500e3, "5g8", reperes)
    assert protocole.valider(message)["centerHz"] == 5_800_000_000
    assert message["spanHz"] == 150_000_000 and message["band"] == "5g8" and message["marks"] == reperes
    assert set(message["binsDb"]) == {-100.0} and len(message["binsDb"]) <= 1024


def test_detection_source_sdr():
    bloc = Bloc(2_429_500_000, 9e6, -60.0, -58.0, -106.0, 0.95, 36)
    message = protocole.detection("n-1", 5, classer_bloc(bloc, 2))
    protocole.valider(message)
    assert message["source"] == "sdr" and message["signature"] == "dji"
    assert message["freqHz"] == 2_429_500_000 and message["bwHz"] == 9_000_000
    assert message["hops"] == 2 and 0 < message["confidence"] <= 0.75
    assert math.isclose(message["snrDb"], -60 - (-106 + 10 * math.log10(36)), abs_tol=0.1)


def test_amplitude_et_relevement_valides():
    amplitude = protocole.amplitude("n-1", 10, 100.0, 2.4445e9, 9e6, [-60.0, -61.5], -96.0, 2.4445e9, "dji")
    assert protocole.valider(amplitude)["noiseFloorDb"] == -96.0
    assert amplitude["followedSignature"] == "dji" and amplitude["followedHz"] == 2_444_500_000
    releve = protocole.relevement("n-1", 10, 2.4445e9, 365.0, 9.0, {"coverage": 0.9})
    assert protocole.valider(releve)["azimuthDeg"] == 5.0 and releve["method"] == "antenna"


def test_iq_avec_echelle():
    message = protocole.iq("n-1", 1, 2.4445e9, 11.25e6, "cs16", b"\x00\x01" * 8, 0, 0.004)
    assert protocole.valider(message)["scale"] == 0.004


def test_valeurs_non_finies_refusees():
    with pytest.raises(MessageInvalide):
        protocole.encoder(protocole.amplitude("n-1", 10, 100.0, 2.4e9, 9e6, [float("nan")], None))
    with pytest.raises(MessageInvalide):
        protocole.valider({"type": "detection", "nodeId": "n", "t": 1, "freqHz": 1, "bwHz": 1, "rssiDb": 1,
                           "snrDb": 1, "signature": "drone", "confidence": 1})


def test_tache_avec_plan_de_balayage():
    tache = protocole.decoder(json.dumps({"type": "task", "taskId": "t-1", "mode": "scan", "centerHz": 868e6,
                                          "spanHz": 2.4e6, "durationMs": 0,
                                          "scanPlanHz": [[2.4e9, 2.4835e9], [862.9e6, 870e6]]}))
    from largebande.moteur import plages_utiles, tache_depuis_message
    plan = tache_depuis_message(tache).plan_hz
    assert plages_utiles(plan, Config(), None) == ((2.4e9, 2.4835e9),)
    assert len(plages_utiles(plan, Config(toutes_bandes=True), None)) == 2
