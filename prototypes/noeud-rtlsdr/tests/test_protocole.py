import base64
import json

import pytest

from noeud import protocole
from noeud.horloge import mesurer
from noeud.protocole import MessageInvalide
from noeud.signature import Candidat, Indice, Signature


def candidat_exemple() -> Candidat:
    return Candidat(Signature.ELRS, Indice.SAUT_LARGE, 0.8, 866_425_000.4, 6_800_000, -41.04, 31.55, True, 9,
                    8.9, 10.1, 30)


def test_hello_suit_le_protocole():
    message = protocole.hello("n-3f2a", "Alpha", "n-91bc", {"sdr": "rtlsdr", "iq": True})
    texte = protocole.encoder(message)
    relu = json.loads(texte)
    assert relu == {"type": "hello", "nodeId": "n-3f2a", "name": "Alpha", "kind": "sdr", "pairedWith": "n-91bc",
                    "caps": {"sdr": "rtlsdr", "iq": True}}


def test_hello_sans_appariement_omet_le_champ():
    assert "pairedWith" not in protocole.hello("n-1", "A", None, {})


def test_detection_arrondie_et_typee():
    relu = json.loads(protocole.encoder(protocole.detection("n-1", 1765500000200, candidat_exemple())))
    assert relu["freqHz"] == 866425000 and isinstance(relu["freqHz"], int)
    assert relu["bwHz"] == 6800000
    assert relu["rssiDb"] == -41.0 and relu["snrDb"] == 31.6
    assert relu["signature"] == "elrs" and relu["confidence"] == 0.8
    assert relu["hopping"] is True and relu["channels"] == 9


def test_spectre_contient_les_champs_obligatoires():
    message = protocole.spectre("n-1", 1, 868e6, 2.4e6, [-71.23, -70.96], -72.5, [-60.0, -61.0])
    relu = protocole.decoder(protocole.encoder(message))
    assert relu["binsDb"] == [-71.2, -71.0]
    assert relu["centerHz"] == 868000000 and relu["spanHz"] == 2400000
    assert relu["maxDb"] == [-60.0, -61.0]


def test_iq_encode_en_base64():
    message = protocole.iq("n-1", 5, 868.4e6, 1e6, "cu8", bytes([1, 2, 3, 4]), 0)
    relu = protocole.decoder(protocole.encoder(message))
    assert base64.b64decode(relu["dataB64"]) == bytes([1, 2, 3, 4])
    assert relu["rateHz"] == 1000000


def test_amplitude_valide():
    message = protocole.amplitude("n-1", 10, 20, 868.4e6, 5e5, [-41.0, -40.62], -60.0)
    assert protocole.decoder(protocole.encoder(message))["samplesDb"] == [-41.0, -40.6]


@pytest.mark.parametrize("texte", [
    '{"type":"inconnu"}',
    '{"type":"task","taskId":"t-1","mode":"danse","centerHz":1,"spanHz":1,"durationMs":0}',
    '{"type":"task","taskId":"t-1","mode":"scan","centerHz":1,"spanHz":1}',
    '{"type":"pong","t0":1,"t1":true,"t2":3}',
    '[1,2]',
])
def test_messages_invalides_refuses(texte):
    with pytest.raises(MessageInvalide):
        protocole.decoder(texte)


def test_tache_du_protocole_acceptee():
    for texte in (
        '{"type":"task","taskId":"t-17","mode":"scan","centerHz":868000000,"spanHz":2400000,"durationMs":0}',
        '{"type":"task","taskId":"t-18","mode":"amplitude","centerHz":868400000,"spanHz":500000,"durationMs":5000}',
        '{"type":"task","taskId":"t-19","mode":"iq","centerHz":868400000,"spanHz":1000000,"durationMs":2000}',
    ):
        assert protocole.decoder(texte)["type"] == "task"


def test_correction_horloge_ntp():
    mesure = mesurer(t0=1000, t1=1540, t2=1541, t3=1081)
    assert mesure.aller_retour_ms == 80
    assert mesure.decalage_ms == 500


def test_rapport_horloge_extension_app_tactique():
    relu = protocole.decoder(protocole.encoder(protocole.horloge("n-1", 38.04, 12.0)))
    assert relu == {"type": "clock", "nodeId": "n-1", "offsetMs": 38.0, "delayMs": 12.0}
