import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from largebande.entrees import EntreeInvalide, LecteurFichierSuivi, ouvrir_entree
from largebande.externe import convertir_ligne, en_detection
from largebande.hackdrone import (LecteurHackdrone, adresse_etat, detections_de_l_etat, est_entree_hackdrone,
                                  lecture_http, situation_de)
from largebande.protocole import valider

ETATS = [json.loads(ligne) for ligne in
         (Path(__file__).parent / "donnees" / "hackdrone-etats.jsonl").read_text(encoding="utf-8").splitlines()]
SANS_SPECTRE, REFERENCE, ARME_VIDE, CONTINU, PERIME, VIDEO_DJI, CONFIRME, SALVES_DJI, SALVES_PERIME = ETATS


def emetteur(**champs):
    return {"f_center_hz": 2_440_000_000, "bw_hz": 20_000_000, "p_dbm": -60.0, "kind": "continuous",
            "excess_db": 20.0, "age_s": 3.0, "stale": False, "primary": False, "signature": None, **champs}


def etat_avec(*emetteurs, fusion=None):
    return {"state": fusion or {}, "spectrum": {"state": "armed", "t": 1_797_000_000.0, "t_rx": 1_797_000_000.1,
                                                "emitters": list(emetteurs)},
            "server": {"t": 1_797_000_000.3}}


def test_rien_avant_la_fin_de_la_reference():
    assert detections_de_l_etat(SANS_SPECTRE) == [] and "rien publié" in situation_de(SANS_SPECTRE)
    assert detections_de_l_etat(REFERENCE) == [] and "référence" in situation_de(REFERENCE)
    assert detections_de_l_etat(ARME_VIDE) == [] and "armé" in situation_de(ARME_VIDE)


def test_emetteur_continu_sans_etiquette():
    [ligne] = detections_de_l_etat(CONTINU)
    assert ligne["signature"] == "unknown" and ligne["confidence"] == 0.33
    assert ligne["freqHz"] == 5_799_985_400 and ligne["bwHz"] == 9_800_000
    assert ligne["rssiDb"] == -79.6 and ligne["snrDb"] == 9.1
    assert "rangeM" not in ligne and ligne["hint"] == "émetteur large continu · 9,8 MHz"


def test_emetteur_perime_non_relaye():
    assert detections_de_l_etat(PERIME) == [] and detections_de_l_etat(SALVES_PERIME) == []


def test_video_dji_avec_distance_passive():
    [ligne] = detections_de_l_etat(VIDEO_DJI)
    assert ligne["signature"] == "dji" and ligne["confidence"] == 0.77
    assert ligne["rangeM"] == pytest.approx(153.5, abs=0.1) and ligne["rangeSigmaM"] == pytest.approx(99.8, abs=0.1)
    assert ligne["rangeSource"] == "passive"
    assert ligne["hint"] == "vidéo DJI (forme du spectre) · 10 MHz · ≈ 154 m ± 100 m (passif)"


def test_confirmation_radar_monte_la_confiance():
    [ligne] = detections_de_l_etat(CONFIRME)
    [sans_radar] = detections_de_l_etat(VIDEO_DJI)
    assert ligne["confidence"] == 0.93 > sans_radar["confidence"] and ligne["rangeM"] == pytest.approx(31.6, abs=0.1)
    assert ligne["rangeSource"] == "fused" and "(radar + passif)" in ligne["hint"]
    assert ligne["hint"].endswith("s'approche à 3 m/s, arrivée dans 12 s")


def test_etiquette_dji_gardee_pendant_les_salves():
    [ligne] = detections_de_l_etat(SALVES_DJI)
    assert ligne["signature"] == "dji"


def test_salves_secondaires_classees_wifi_et_principales_gardees():
    secondaire, principale = detections_de_l_etat(etat_avec(emetteur(kind="bursty"),
                                                            emetteur(kind="bursty", primary=True)))
    assert secondaire["signature"] == "wifi" and secondaire["confidence"] == 0.5
    assert principale["signature"] == "unknown" and principale["confidence"] == 0.62


def test_distance_reservee_a_la_cible_principale():
    fusion = {"detected": True, "sources": ["rsa"], "verdict": "passive", "range_m": 80.0, "range_sigma_m": 30.0}
    secondaire, principale = detections_de_l_etat(etat_avec(emetteur(), emetteur(primary=True), fusion=fusion))
    assert "rangeM" not in secondaire and secondaire["confidence"] == 0.5 < principale["confidence"]
    assert principale["rangeM"] == 80.0 and principale["rangeSigmaM"] == 30.0


def test_distance_ignoree_si_le_passif_ne_voit_plus():
    fusion = {"detected": True, "sources": ["radar"], "verdict": "radar_only", "range_m": 12.0}
    [ligne] = detections_de_l_etat(etat_avec(emetteur(primary=True), fusion=fusion))
    assert "rangeM" not in ligne


def test_valeurs_absentes_ou_malformees_tolerees():
    etat = etat_avec(emetteur(p_dbm=None, excess_db=None), emetteur(f_center_hz=None), "pas un objet")
    [ligne] = detections_de_l_etat(etat)
    assert "rssiDb" not in ligne and "snrDb" not in ligne
    assert detections_de_l_etat({"spectrum": {"emitters": "?"}, "state": None}) == []


def test_detecteur_arrete_signale():
    etat = etat_avec(emetteur())
    etat["server"]["t"] = etat["spectrum"]["t_rx"] + 10
    assert "ne publie plus" in situation_de(etat)


@pytest.mark.parametrize("entree, attendu", [
    ("hackdrone", "http://127.0.0.1:8000/api/state"),
    ("hackdrone:18000", "http://127.0.0.1:18000/api/state"),
    ("HACKDRONE:http://192.168.1.20:8000/", "http://192.168.1.20:8000/api/state"),
])
def test_adresses(entree, attendu):
    assert est_entree_hackdrone(entree) and adresse_etat(entree) == attendu


def test_adresse_refusee_et_fichier_homonyme():
    with pytest.raises(EntreeInvalide):
        adresse_etat("hackdrone:ftp://hote")
    assert not est_entree_hackdrone("hackdrone.jsonl")
    assert isinstance(ouvrir_entree("hackdrone.jsonl"), LecteurFichierSuivi)
    assert isinstance(ouvrir_entree("hackdrone:18000"), LecteurHackdrone)


def test_lecteur_ne_relaie_qu_une_fois_chaque_spectre():
    etats = iter([VIDEO_DJI, VIDEO_DJI, CONFIRME])
    lecteur = LecteurHackdrone("http://essai", lire_etat=lambda: next(etats), periode_s=0)
    premieres, repetees, suivantes = lecteur.lire(0), lecteur.lire(0), lecteur.lire(0)
    assert len(premieres) == 1 and repetees == [] and len(suivantes) == 1


def test_lecteur_survit_a_un_tableau_de_bord_absent(caplog):
    reponses = iter([ConnectionRefusedError("refusé"), ValueError("pas du JSON"), VIDEO_DJI])

    def lire_etat():
        reponse = next(reponses)
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    lecteur = LecteurHackdrone("http://essai", lire_etat=lire_etat, periode_s=0)
    with caplog.at_level("INFO", logger="largebande.hackdrone"):
        assert lecteur.lire(0) == [] and lecteur.lire(0) == [] and len(lecteur.lire(0)) == 1
    assert sum("injoignable" in message for message in caplog.messages) == 2
    assert any("armé" in message for message in caplog.messages)


def test_ligne_relayee_devient_une_detection_valide():
    lecteur = LecteurHackdrone("http://essai", lire_etat=lambda: CONFIRME, periode_s=0)
    [ligne] = lecteur.lire(0)
    instant_ms = CONFIRME["spectrum"]["t"] * 1000
    [detection] = convertir_ligne(ligne, instant_ms)
    message = valider(en_detection("n-essai", int(detection.t_local_ms), detection))
    assert message["signature"] == "dji" and message["external"] is True and "assumed" not in message
    assert message["rangeM"] == 31.6 and message["rangeSigmaM"] == 2.5
    assert message["hint"].startswith("vidéo DJI") and message["t"] == int(instant_ms)


def test_distance_acceptee_de_tout_detecteur_externe():
    [detection] = convertir_ligne('{"freq": 5800, "label": "dji", "distance_m": 120, "range_sigma_m": 40}', 0.0)
    assert detection.portee_m == 120 and detection.portee_sigma_m == 40
    [sans_distance] = convertir_ligne('{"freq": 5800, "range": -1, "range_sigma_m": 40}', 0.0)
    assert sans_distance.portee_m is None and sans_distance.portee_sigma_m is None


def test_lecture_http_reelle():
    class Reponse(BaseHTTPRequestHandler):
        def do_GET(self):
            corps = json.dumps(VIDEO_DJI).encode("utf-8") if self.path == "/api/state" else b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *_):
            return None

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Reponse)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        lecteur = ouvrir_entree(f"hackdrone:{serveur.server_address[1]}")
        [ligne] = lecteur.lire(0)
        assert json.loads(ligne)["signature"] == "dji"
        assert lecture_http(lecteur.adresse)()["spectrum"]["state"] == "armed"
    finally:
        serveur.shutdown()
        serveur.server_close()
