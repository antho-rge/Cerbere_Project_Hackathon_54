import json

from identifier import Observation, avertissements, classer, constructeur_de_mac, observation_depuis_detection
from identifier.__main__ import main
from identifier.classement import PLAFOND_SPECTRE_SEUL


def ids(candidats):
    return [candidat.id for candidat in candidats]


def test_tello_par_ssid_et_oui():
    candidats = classer(Observation(ssid="TELLO-5A1B2C", mac="60:60:1f:12:34:56"))
    assert candidats[0].id == "ryze-tello"
    assert candidats[0].confiance > 0.75
    assert any("SSID" in raison for raison in candidats[0].raisons)


def test_remote_id_ble_pointe_la_fiche_du_transport():
    candidats = classer(Observation(transport_remote_id="ble4", uuid_ble="fffa"))
    assert candidats[0].id == "remoteid-ble4"
    assert candidats[0].confiance > 0.9


def test_balise_wifi_remote_id_dji():
    candidats = classer(Observation(ssid="RID-1581F5FJD239400CS0XY", elements_vendeur=("FA:0B:BC",), transport_remote_id="wifi-beacon"))
    assert candidats[0].id == "remoteid-wifi-beacon"


def test_droneid_wifi_par_element_vendeur():
    candidats = classer(Observation(elements_vendeur=("26:37:12",), mac="60:60:1f:00:00:01"))
    assert candidats[0].id == "dji-wifi"


def test_anafi_par_oui_parrot():
    candidats = classer(Observation(mac="90:03:b7:4a:11:22", ssid="ANAFI-H123456"))
    assert candidats[0].id == "parrot-anafi"


def test_spectre_seul_est_plafonne_et_signale():
    observation = Observation(freq_mhz=2440, largeur_mhz=20, forme="ofdm-continu")
    candidats = classer(observation, limite=10)
    assert candidats
    assert all(candidat.confiance <= PLAFOND_SPECTRE_SEUL for candidat in candidats)
    assert "dji-ocusync2" in ids(candidats)
    assert any("spectre seul" in note for note in avertissements(observation, candidats))


def test_rafale_droneid_classee_droneid_en_tete():
    candidats = classer(Observation(freq_mhz=2429.5, largeur_mhz=10, forme="ofdm-rafales", cadence_ms=640, duree_rafale_ms=0.64))
    assert candidats[0].id == "dji-droneid"


def test_video_analogique_58():
    candidats = classer(Observation(freq_mhz=5800, largeur_mhz=6, forme="fm-continu"))
    assert candidats[0].id == "video-analogique-58"


def test_elrs_24_par_rafales_etroites():
    candidats = classer(Observation(freq_mhz=2425.4, largeur_mhz=0.8, forme="rafales-saut", cadence_ms=4))
    assert candidats[0].id == "elrs-24"


def test_frequence_hors_bande_exclut():
    assert "video-analogique-58" not in ids(classer(Observation(freq_mhz=2440, largeur_mhz=6), limite=30))


def test_mac_aleatoire_ignore_l_oui():
    observation = Observation(mac="62:60:1f:12:34:56")
    assert classer(observation) == []
    assert any("aléatoire" in note for note in avertissements(observation, []))


def test_constructeur_bloc_28_bits():
    assert constructeur_de_mac("18:d7:93:61:00:00").startswith("Autel")
    assert constructeur_de_mac("18:d7:93:01:00:00") is None
    assert constructeur_de_mac("90:03:B7:00:00:00") == "Parrot Sa"


def test_message_detection_du_protocole():
    message = {"type": "detection", "freqHz": 2437000000, "bwHz": 20000000, "source": "wifi-ap", "mac": "60:60:1f:12:34:56", "ssid": "TELLO-ABCDEF"}
    assert classer(observation_depuis_detection(message))[0].id == "ryze-tello"


def test_detection_dji_wifi_du_noeud_wifi_ble():
    message = {"type": "detection", "source": "remoteid", "transport": "dji-wifi", "mac": "60:60:1f:00:00:02", "freqHz": 2437000000}
    assert classer(observation_depuis_detection(message))[0].id == "dji-wifi"


def test_ligne_de_commande_json(capsys):
    assert main(["observer", "--ssid", "TELLO-5A1B2C", "--json"]) == 0
    sortie = json.loads(capsys.readouterr().out)
    assert sortie["candidats"][0]["id"] == "ryze-tello"


def test_ligne_de_commande_fiche_et_liste(capsys):
    assert main(["fiche", "dji-droneid"]) == 0
    assert "DroneID" in capsys.readouterr().out
    assert main(["liste"]) == 0
    assert "remoteid-ble4" in capsys.readouterr().out
    assert main(["fiche", "inexistante"]) == 1


def test_point_d_acces_dji_va_vers_la_fiche_wifi():
    candidats = classer(Observation(mac="60:60:1f:00:00:01", freq_mhz=2437, largeur_mhz=20))
    assert candidats[0].id == "dji-wifi"


def test_a_egalite_les_fiches_actuelles_et_sures_passent_devant():
    candidats = classer(Observation(freq_mhz=2440, largeur_mhz=20, forme="ofdm-continu"))
    assert candidats[0].id == "dji-ocusync2"
