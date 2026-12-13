import json
import socket
import time

import pytest

from largebande.config import Config, TypeSource
from largebande.entrees import EntreeInvalide, LecteurFichierSuivi, LecteurUdp, analyser_udp, ouvrir_entree
from largebande.externe import LigneIllisible, convertir_ligne
from largebande.horloge import Horloge
from largebande.protocole import valider
from largebande.relais import RelaisExterne

MAINTENANT_MS = 1_765_500_000_000.0


def une(ligne: str):
    [detection] = convertir_ligne(ligne, MAINTENANT_MS)
    return detection


def test_format_complet():
    detection = une('{"freqHz": 2444500000, "bwHz": 9000000, "rssiDb": -55, "snrDb": 28, "signature": "dji", '
                    '"confidence": 0.8, "t": 1765500000123}')
    assert (detection.freq_hz, detection.largeur_hz, detection.niveau_db, detection.snr_db) == (2444500000, 9e6, -55, 28)
    assert detection.signature == "dji" and detection.indice is None and detection.supposes == ()
    assert detection.t_local_ms == 1765500000123


@pytest.mark.parametrize("ligne, frequence", [
    ('{"freq": 2437}', 2437e6),
    ('{"frequency": 2.437}', 2.437e9),
    ('{"freq": 2437000000}', 2437e6),
    ('{"freq_mhz": 5785.5}', 5785.5e6),
    ('{"frequency": "5.8 GHz"}', 5.8e9),
    ('{"freq": "2437,5 MHz"}', 2437.5e6),
])
def test_alias_de_frequence(ligne, frequence):
    assert une(ligne).freq_hz == pytest.approx(frequence)


def test_alias_de_niveau_largeur_et_nom():
    detection = une('{"freq": 2440, "bw": 20, "power": -61, "noise": -95, "label": "Wi-Fi", "conf": 70}')
    assert detection.largeur_hz == 20e6 and detection.niveau_db == -61 and detection.snr_db == 34
    assert detection.signature == "wifi" and detection.confiance == 0.7


def test_nom_inconnu_va_dans_hint():
    detection = une('{"freq": 5785, "name": "FHSS non classé", "rssi": -80, "snr": 12}')
    assert detection.signature == "unknown" and detection.indice == "FHSS non classé"
    assert detection.confiance == 0.3


def test_nom_dji_garde_le_libelle():
    detection = une('{"freq": 2444.5, "label": "DJI OcuSync 3"}')
    assert detection.signature == "dji" and detection.indice == "DJI OcuSync 3"
    assert set(detection.supposes) == {"bwHz", "snrDb", "rssiDb", "confidence", "t"}
    assert detection.largeur_hz == 10e6 and detection.snr_db == 15


def test_enveloppe_detection_ignoree_et_horodatages():
    secondes = une(f'{{"type": "detection", "freq": 2437, "signature": "elrs", "time": {MAINTENANT_MS / 1000 - 2}}}')
    assert secondes.signature == "elrs" and secondes.t_local_ms == pytest.approx(MAINTENANT_MS - 2000)
    iso = une('{"freq": 2437, "timestamp": "2025-12-12T00:40:00Z"}')
    assert iso.t_local_ms == MAINTENANT_MS
    assert "t" not in iso.supposes


def test_liste_de_detections_sur_une_ligne():
    assert len(convertir_ligne('[{"freq": 2437}, {"freq": 5785}]', MAINTENANT_MS)) == 2


@pytest.mark.parametrize("ligne", ['{"freq": ', '{"snr": 20}', '[1, 2]', '"texte"', '{"freq": -5}',
                                   '{"freq": "beaucoup"}', '{"freq": true}'])
def test_lignes_illisibles(ligne):
    with pytest.raises(LigneIllisible):
        convertir_ligne(ligne, MAINTENANT_MS)


def relais(envoyer_wifi: bool = False):
    messages = []
    config = Config(source=TypeSource.EXTERNE, noeud_id="n-ext", envoyer_wifi=envoyer_wifi, detections_par_s=1000)
    return RelaisExterne(config, lambda: None, messages.append, Horloge()), messages


def test_relais_compte_les_illisibles_et_envoie_des_detections_valides():
    relai, messages = relais()
    for ligne in ['{"freq": 2444.5, "label": "dji", "snr": 25, "rssi": -60}', "pas du json", "", "# commentaire",
                  '{"freq": 2437, "label": "wifi"}', '{"freq": 2412, "label": "wifi", "mac": "aa:bb:cc:dd:ee:ff"}',
                  '{"freq": 5785, "name": "inconnu du protocole"}']:
        relai.traiter_ligne(ligne)
    assert relai.lignes_lues == 5 and relai.illisibles == 1 and relai.wifi_ecartees == 1
    assert [m["signature"] for m in messages] == ["dji", "wifi", "unknown"]
    for message in messages:
        valider(message)
        assert message["nodeId"] == "n-ext" and message["source"] == "sdr"
    assert messages[1]["mac"] == "aa:bb:cc:dd:ee:ff"
    assert messages[2]["hint"] == "inconnu du protocole"
    assert "illisibles 1" in relai.decrire_activite()


def test_relais_regroupe_les_rafales():
    messages = []
    relai = RelaisExterne(Config(source=TypeSource.EXTERNE, noeud_id="n-ext"), lambda: None, messages.append,
                          Horloge())
    for _ in range(10):
        relai.traiter_ligne('{"freq": 2444.5, "label": "dji"}')
    assert len(messages) == 1 and relai.regroupees == 9


def test_relais_ignore_les_taches():
    relai, messages = relais()
    relai.definir_tache({"taskId": "t-1", "mode": "amplitude"})
    assert messages == []


def test_entree_udp_locale_seulement():
    assert analyser_udp("udp:9870") == ("127.0.0.1", 9870)
    assert analyser_udp("udp://127.0.0.1:9871") == ("127.0.0.1", 9871)
    with pytest.raises(EntreeInvalide):
        ouvrir_entree("udp:0.0.0.0:9870")
    with pytest.raises(EntreeInvalide):
        ouvrir_entree("udp:192.168.1.5:9870")


def test_lecteur_udp_recoit_des_lignes():
    lecteur = LecteurUdp("127.0.0.1", 0)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as prise:
            prise.sendto(b'{"freq": 2437}\n{"freq": 5785}', ("127.0.0.1", lecteur.port))
        assert lecteur.lire(2.0) == ['{"freq": 2437}', '{"freq": 5785}']
        assert lecteur.lire(0.05) == []
    finally:
        lecteur.fermer()


def test_fichier_suivi_lit_les_ajouts_et_survit_a_la_troncature(tmp_path):
    chemin = tmp_path / "detections.jsonl"
    chemin.write_text('{"freq": 1}\n', encoding="utf-8")
    lecteur = LecteurFichierSuivi(chemin)
    assert lecteur.lire(0.01) == []
    with chemin.open("a", encoding="utf-8") as fichier:
        fichier.write('{"freq": 2437}\n{"freq": 58')
    assert lecteur.lire(0.01) == ['{"freq": 2437}']
    with chemin.open("a", encoding="utf-8") as fichier:
        fichier.write('00}\n')
    assert lecteur.lire(0.01) == ['{"freq": 5800}']
    chemin.write_text('{"freq": 9}\n', encoding="utf-8")
    assert lecteur.lire(0.01) == ['{"freq": 9}']


def test_fichier_absent_attendu(tmp_path):
    lecteur = LecteurFichierSuivi(tmp_path / "plus-tard.jsonl")
    debut = time.monotonic()
    assert lecteur.lire(0.05) == []
    assert time.monotonic() - debut < 1
    (tmp_path / "plus-tard.jsonl").write_text(json.dumps({"freq": 2437}) + "\n", encoding="utf-8")
    assert lecteur.lire(0.05) == ['{"freq": 2437}']
