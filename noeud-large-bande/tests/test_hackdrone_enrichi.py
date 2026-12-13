import base64
import copy
import itertools
import json
import time
import urllib.error
from pathlib import Path

import pytest

from faux_pf_fusion import FauxPfFusion, demarrer, lire_etats
from largebande.analyse import analyse_en_protocole, signature_de_l_analyse
from largebande.config import Config, TypeSource
from largebande.entrees import ouvrir_entree
from largebande.externe import convertir_ligne, en_detection
from largebande.flux_spectre import CadenceParBande, cadence_effective, nom_de_bande
from largebande.hackdrone import (LecteurHackdrone, SuiviSante, confiance_mesuree, detections_de_l_etat,
                                  etiquette_de, lecture_chemins, source_de_la_distance)
from largebande.hackdrone_flux import FluxFft, adresse_flux
from largebande.hackdrone_iq import RouteAbsente, SuiviCaptures
from largebande.hackdrone_spectre import spectres_par_bande
from largebande.horloge import Horloge
from largebande.protocole import MessageInvalide, valider
from largebande.relais import RelaisExterne

DONNEES = Path(__file__).parent / "donnees"
ANALYSE_DJI, SATURE = lire_etats(DONNEES / "hackdrone-etats-analyse.jsonl")
ANCIENS = lire_etats(DONNEES / "hackdrone-etats.jsonl")
MOTS_DE_MODELE = ("mavic", "mini", "avata", "phantom", "air 2", "air 3", "inspire", "matrice", "fpv combo")


def detection_par_frequence(etat, frequence_hz):
    return next(ligne for ligne in detections_de_l_etat(etat) if ligne["freqHz"] == frequence_hz)


def test_analyse_convertie_en_camel_case():
    brute = ANALYSE_DJI["spectrum"]["emitters"][0]["analysis"]
    analyse = analyse_en_protocole(brute)
    assert analyse["t"] == int(round(brute["t"] * 1000)) and analyse["family"] == "dji-ocusync"
    assert analyse["occupiedBwHz"] == 18_200_000 and analyse["subcarrierHz"] == 15_000
    assert analyse["symbolUs"] == 66.7 and analyse["cpRatio"] == 0.07 and analyse["paprDb"] == 9.8
    assert analyse["burstMs"] is None and analyse["videoStandard"] is None
    assert analyse["captureId"] == "iq-20261212-180501-5800MHz" and "capture" not in analyse
    assert analyse["sampleRateHz"] == 56_000_000 and analyse["evidence"][0].startswith("corrélation")
    assert not any("_" in cle for cle in analyse)
    assert analyse_en_protocole(analyse) == analyse


@pytest.mark.parametrize("famille, signature", [
    ("dji_ocusync", "dji"), ("wifi", "wifi"), ("analog_video", "analog-video"), ("fhss_chirp", "elrs"),
    ("fhss_fsk", "unknown"), ("ofdm", "unknown"), ("unknown", None), ("radar_militaire", None),
])
def test_table_famille_vers_signature(famille, signature):
    analyse = analyse_en_protocole({"t": 1.0, "family": famille, "label": "essai", "confidence": 0.5})
    assert signature_de_l_analyse(analyse) == signature


def test_analyse_sans_label_ou_sans_instant_ignoree():
    assert analyse_en_protocole({"family": "wifi", "label": "x"}) is None
    assert analyse_en_protocole({"t": 1.0, "family": "wifi"}) is None
    assert analyse_en_protocole("pas un objet") is None


def test_detection_enrichie_de_la_cible_principale():
    ligne = detection_par_frequence(ANALYSE_DJI, 5_800_000_000)
    assert ligne["signature"] == "dji" and ligne["rangeSource"] == "fused"
    assert ligne["radialSpeedMs"] == -4.2 and ligne["radialSpeedSigmaMs"] == 0.6
    assert ligne["emission"] == "continuous" and ligne["isCalibrated"] is True
    assert ligne["analysis"]["family"] == "dji-ocusync"
    assert ligne["hint"] == ("OFDM 15 kHz de type DJI OcuSync · 18 MHz · ≈ 120 m ± 40 m (radar + passif) · "
                             "s'approche à 4 m/s, arrivée dans 29 s")


def test_vitesse_radiale_garde_le_signe_de_hackdrone():
    etat = copy.deepcopy(ANALYSE_DJI)
    etat["state"].update({"v_radial_mps": 3.0, "approaching": False, "eta_s": None})
    ligne = detection_par_frequence(etat, 5_800_000_000)
    assert ligne["radialSpeedMs"] == 3.0 and "s'éloigne à 3 m/s" in ligne["hint"]


def test_signature_suit_l_analyse_et_secondaires_sans_distance():
    wifi = detection_par_frequence(ANALYSE_DJI, 2_437_000_000)
    assert wifi["signature"] == "wifi" and wifi["emission"] == "bursty" and wifi["hint"] == "Wi-Fi · 17 MHz"
    assert "rangeM" not in wifi and "radialSpeedMs" not in wifi
    sans_analyse = detection_par_frequence(ANALYSE_DJI, 5_865_000_000)
    assert sans_analyse["signature"] == "unknown" and "analysis" not in sans_analyse
    analogique = detection_par_frequence(SATURE, 5_865_000_000)
    assert analogique["signature"] == "analog-video" and analogique["hint"].startswith("vidéo analogique PAL · 8 MHz")


def test_analyse_ofdm_ne_retire_pas_la_forme_dji():
    etat = copy.deepcopy(ANALYSE_DJI)
    etat["spectrum"]["emitters"][0]["analysis"]["family"] = "ofdm"
    ligne = detection_par_frequence(etat, 5_800_000_000)
    assert ligne["signature"] == "dji" and ligne["analysis"]["family"] == "ofdm"
    assert ligne["hint"].startswith("OFDM 15 kHz · 18 MHz")


def test_aucun_nom_de_modele_dans_les_indices():
    for etat in (ANALYSE_DJI, SATURE, *ANCIENS):
        for ligne in detections_de_l_etat(etat):
            assert not any(mot in ligne["hint"].lower() for mot in MOTS_DE_MODELE)
            assert len(ligne["hint"]) <= 120


@pytest.mark.parametrize("fusion, attendu", [
    ({"sources": ["rsa", "radar"], "passive_range_m": 150.0, "radar_range_m": 118.0}, "fused"),
    ({"sources": ["rsa", "radar"], "passive_range_m": None, "radar_range_m": 118.0}, "radar"),
    ({"sources": ["rsa"], "passive_range_m": 150.0, "radar_range_m": 118.0}, "passive"),
    ({"sources": ["rsa"], "passive_range_m": None, "radar_range_m": None}, "passive"),
])
def test_origine_de_la_distance(fusion, attendu):
    assert source_de_la_distance(fusion) == attendu


def test_confiance_suit_les_mesures():
    assert confiance_mesuree([], False) == 0.05 and confiance_mesuree([0.99, 0.99], False) == 0.95
    assert confiance_mesuree([0.5, 0.5], True) < confiance_mesuree([0.5, 0.5], False)
    confirme = detection_par_frequence(ANALYSE_DJI, 5_800_000_000)["confidence"]
    sature_sans_radar = detection_par_frequence(SATURE, 5_800_000_000)["confidence"]
    assert confirme == 0.95 and sature_sans_radar < 0.6
    etat = copy.deepcopy(ANALYSE_DJI)
    etat["spectrum"]["emitters"][1]["excess_db"] = 6.0
    assert detection_par_frequence(etat, 2_437_000_000)["confidence"] < \
        detection_par_frequence(ANALYSE_DJI, 2_437_000_000)["confidence"]


def test_ligne_enrichie_traverse_le_convertisseur_generique():
    for ligne in detections_de_l_etat(ANALYSE_DJI):
        [detection] = convertir_ligne(json.dumps(ligne, ensure_ascii=False), ligne["t"] * 1000)
        message = valider(en_detection("n-essai", int(detection.t_local_ms), detection))
        for champ in ("rangeSource", "radialSpeedMs", "radialSpeedSigmaMs", "emission", "isCalibrated", "analysis"):
            assert message.get(champ) == ligne.get(champ)
        assert "assumed" not in message


def test_detecteur_quelconque_peut_envoyer_une_analyse_en_snake_case():
    ligne = json.dumps({"freq_mhz": 5800, "label": "dji", "range_m": 90, "range_source": "radar",
                        "radial_speed_ms": -2, "emission": "continuous", "is_calibrated": False,
                        "analysis": {"t": 1797100000.0, "family": "dji_ocusync", "label": "OFDM", "confidence": 0.6}})
    [detection] = convertir_ligne(ligne, 0.0)
    message = valider(en_detection("n-essai", 1, detection))
    assert message["rangeSource"] == "radar" and message["radialSpeedMs"] == -2 and message["isCalibrated"] is False
    assert message["analysis"]["family"] == "dji-ocusync" and message["analysis"]["t"] == 1797100000000
    [sans_distance] = convertir_ligne('{"freq": 5800, "range_source": "radar", "emission": "pulsé"}', 0.0)
    assert sans_distance.complements == {}


def test_un_spectre_par_bande_avec_ses_reperes():
    bande_24, bande_58 = spectres_par_bande(ANALYSE_DJI["spectrum"], etiquette_de)
    assert bande_24["band"] == "2g4" and bande_24["centerHz"] == 2_440_000_000 and bande_24["spanHz"] == 81_000_000
    assert bande_58["band"] == "5g8" and bande_58["centerHz"] == 5_805_000_000 and len(bande_58["binsDb"]) == 161
    assert bande_58["noiseFloorDb"] == -95.0 and max(bande_58["binsDb"]) == -77.0
    assert all(valeur * 2 == int(valeur * 2) for valeur in bande_24["binsDb"] + bande_58["binsDb"])
    assert bande_24["marks"] == [{"freqHz": 2_437_000_000, "label": "wifi", "bwHz": 20_000_000}]
    assert [marque["label"] for marque in bande_58["marks"]] == ["dji", "unknown"]
    for message in (bande_24, bande_58):
        valider({**message, "nodeId": "n-essai", "t": int(message["t"])})
    assert spectres_par_bande({"f_hz": [1, 2], "p_dbm": [None, None]}, etiquette_de) == []


def test_spectre_trop_fin_ramene_a_1024_cases():
    frequences = [5.725e9 + 50e3 * rang for rang in range(3000)]
    spectre = {"t": 1.0, "f_hz": frequences, "p_dbm": [-90.0] * 2999 + [-40.0], "emitters": []}
    [message] = spectres_par_bande(spectre, etiquette_de)
    assert len(message["binsDb"]) <= 1024 and message["binsDb"][-1] == -40.0


@pytest.mark.parametrize("bas, haut, nom", [(2.4e9, 2.4835e9, "2g4"), (5.725e9, 5.875e9, "5g8"),
                                           (862.9e6, 870e6, "868"), (3.5e9, 3.6e9, "3550")])
def test_noms_de_bande(bas, haut, nom):
    assert nom_de_bande(bas, haut) == nom


def test_cadence_par_bande_et_coupure():
    instant = [0.0]
    cadence = CadenceParBande(cadence_effective(None), horloge=lambda: instant[0])
    assert cadence.cadence_hz == 5.0 and cadence_effective(12) == 5.0 and cadence_effective(1) == 1.0
    assert cadence.accepte("2g4") and cadence.accepte("5g8") and not cadence.accepte("2g4")
    instant[0] = 0.19
    assert cadence.accepte("2g4")
    assert not CadenceParBande(cadence_effective(0)).accepte("2g4")


def test_sante_une_ligne_par_changement(caplog):
    sante = SuiviSante()
    with caplog.at_level("INFO", logger="largebande.hackdrone"):
        for etat in (ANALYSE_DJI, ANALYSE_DJI, SATURE, SATURE, ANALYSE_DJI):
            sante.noter(etat)
    textes = caplog.messages
    assert sum("radar muet" in texte for texte in textes) == 1
    assert sum("saturé" in texte for texte in textes) == 1
    assert sum("sans saturation" in texte for texte in textes) == 1
    assert sum("radar entendu" in texte for texte in textes) == 1
    assert not any("récepteur" in texte for texte in textes)


class FauxChemins:
    def __init__(self, captures, absent=False):
        self.captures = captures
        self.absent = absent
        self.demandes = []

    def __call__(self, chemin):
        self.demandes.append(chemin)
        if self.absent:
            raise RouteAbsente(chemin)
        if chemin == "/api/iq":
            return {"captures": self.captures}
        identifiant = chemin.split("/")[3]
        return {"id": identifiant, "t": 1797100000.0, "center_hz": 5.8e9, "sample_rate_hz": 2e7, "format": "cs8",
                "duration_ms": 1.0, "data_b64": base64.b64encode(b"\x01\x02" * 1000).decode()}


def capture(identifiant, frequence_hz, t=1797100000.0):
    return {"id": identifiant, "t": t, "emitter_hz": frequence_hz, "center_hz": frequence_hz,
            "analysis": {"t": t, "family": "dji_ocusync", "label": "OFDM", "confidence": 0.7, "capture": identifiant}}


def etat_iq(nombre, server_t=1797100001.0):
    return {"iq": {"enabled": True, "backend": "rsa", "captures": nombre, "last_t": nombre, "last_error": None},
            "server": {"t": server_t}}


def test_un_extrait_par_emetteur_et_par_minute():
    instant = [0.0]
    chemins = FauxChemins([capture("iq-b", 5.8e9), capture("iq-a", 5.8e9), capture("iq-w", 2.437e9)])
    suivi = SuiviCaptures(chemins, budget_octets_s=float("inf"), horloge=lambda: instant[0])
    premiers = suivi.suivre(etat_iq(3))
    assert [message["captureId"] for message in premiers] == ["iq-b", "iq-w"]
    assert premiers[0]["analysis"]["captureId"] == "iq-b" and premiers[0]["freqHz"] == 5_800_000_000
    assert suivi.suivre(etat_iq(3)) == [] and suivi.ecartees_emetteur == 1
    chemins.captures.insert(0, capture("iq-c", 5.8e9))
    instant[0] = 30.0
    assert suivi.suivre(etat_iq(4)) == []
    chemins.captures.insert(0, capture("iq-d", 5.8e9))
    instant[0] = 61.0
    assert [message["captureId"] for message in suivi.suivre(etat_iq(5))] == ["iq-d"]


def test_budget_global_en_octets_par_seconde():
    instant = [0.0]
    chemins = FauxChemins([capture("iq-1", 5.8e9), capture("iq-2", 2.44e9)])
    suivi = SuiviCaptures(chemins, budget_octets_s=1000, horloge=lambda: instant[0])
    assert len(suivi.suivre(etat_iq(2))) == 1 and suivi.ecartees_budget == 1
    chemins.captures.insert(0, capture("iq-3", 2.44e9))
    instant[0] = 1.0
    assert suivi.suivre(etat_iq(3)) == []
    chemins.captures.insert(0, capture("iq-4", 2.44e9))
    instant[0] = 3.0
    assert [message["captureId"] for message in suivi.suivre(etat_iq(4))] == ["iq-4"]


def test_captures_trop_anciennes_ou_illisibles_ignorees():
    chemins = FauxChemins([capture("iq-vieux", 5.8e9, t=1797099000.0), capture("mauvais id!", 2.4e9)])
    suivi = SuiviCaptures(chemins, budget_octets_s=1e9)
    assert suivi.suivre(etat_iq(2)) == [] and suivi.refusees == 1


def test_hackdrone_ancien_une_seule_ligne(caplog):
    absent = FauxChemins([], absent=True)
    suivi = SuiviCaptures(absent, budget_octets_s=1e9)
    with caplog.at_level("INFO", logger="largebande.hackdrone"):
        for _ in range(3):
            assert suivi.suivre({"server": {"t": 1.0}}) == []
        for nombre in range(3):
            assert suivi.suivre(etat_iq(nombre)) == []
    assert sum("champ iq absent" in texte for texte in caplog.messages) == 1
    assert sum("absent : extraits non relayés" in texte for texte in caplog.messages) == 1
    assert absent.demandes == ["/api/iq"]


def test_lecteur_ancien_hackdrone_inchange():
    lecteur = LecteurHackdrone("http://essai", lire_etat=lambda: ANCIENS[6], periode_s=0,
                               lire_chemin=FauxChemins([], absent=True))
    [ligne] = lecteur.lire(0)
    assert json.loads(ligne)["signature"] == "dji" and lecteur.annexes() == []


def test_flux_ne_relaie_pas_deux_fois_le_meme_spectre():
    publies = []
    instants = itertools.count()
    flux = FluxFft("http://127.0.0.1:1/api/state", publies.append,
                   CadenceParBande(5.0, horloge=lambda: next(instants)), etiquette_de, lambda chemin: {})
    assert flux.traiter(ANALYSE_DJI["spectrum"]) == 2 and flux.traiter(ANALYSE_DJI["spectrum"]) == 0
    assert flux.traiter(SATURE["spectrum"]) == 2 and flux.traiter({"pas": "de spectre"}) == 0
    assert [message["band"] for message in publies] == ["2g4", "5g8", "2g4", "5g8"]
    assert adresse_flux("https://hote:8443/api/state") == "wss://hote:8443/ws/fft"


class Relais:
    def __init__(self):
        self.emis = []
        horloge = Horloge()
        horloge.enregistrer_pong(0, 1000, 1000, 0)
        self.relais = RelaisExterne(Config(source=TypeSource.EXTERNE, noeud_id="n-essai", envoyer_wifi=True),
                                    lambda: None, self.emis.append, horloge)


def test_relais_publie_spectre_et_capture_avec_horloge_corrigee():
    essai = Relais()
    spectre = spectres_par_bande(ANALYSE_DJI["spectrum"], etiquette_de)[1]
    [extrait] = SuiviCaptures(FauxChemins([capture("iq-1", 5.8e9)]), 1e9).suivre(etat_iq(1))
    essai.relais.publier_annexe(spectre)
    essai.relais.publier_annexe(extrait)
    publie_spectre, publie_capture = essai.emis
    assert publie_spectre["nodeId"] == "n-essai" and publie_spectre["t"] == int(spectre["t"]) + 1000
    assert publie_capture["type"] == "capture" and publie_capture["t"] == 1797100000000 + 1000
    assert essai.relais.compteurs == {"spectrum": 1, "capture": 1}
    essai.relais.publier_annexe({**extrait, "captureId": "a b"})
    assert len(essai.emis) == 2 and essai.relais.annexes_refusees == 1


@pytest.mark.parametrize("modification, raison", [
    ({"captureId": "x" * 81}, "captureId"),
    ({"format": "cf32"}, "format"),
    ({"dataB64": base64.b64encode(bytes(1_048_577)).decode()}, "1 Mio"),
    ({"analysis": {"t": 1, "family": "dji_ocusync", "label": "x", "confidence": 1}}, "famille"),
])
def test_capture_refusee_par_le_protocole(modification, raison):
    message = {"type": "capture", "nodeId": "n", "t": 1, "captureId": "iq-1", "centerHz": 5.8e9, "rateHz": 2e7,
               "format": "cs8", "dataB64": base64.b64encode(b"ab").decode(), **modification}
    with pytest.raises(MessageInvalide, match=raison):
        valider(message)


def test_detection_aux_champs_mal_formes_refusee():
    base = {"type": "detection", "nodeId": "n", "t": 1, "freqHz": 1.0, "bwHz": 1.0, "rssiDb": -50.0, "snrDb": 10.0,
            "signature": "dji", "confidence": 0.5}
    for champ, valeur in (("rangeSource", "laser"), ("emission", "pulsée"), ("isCalibrated", "oui"),
                          ("radialSpeedMs", "vite")):
        with pytest.raises(MessageInvalide):
            valider({**base, champ: valeur})


@pytest.fixture
def faux_pf_fusion():
    def lancer(ancien=False, sans_flux=False):
        faux = FauxPfFusion(lire_etats(DONNEES / "hackdrone-etats-analyse.jsonl"), 0.6, 0.0, ancien, sans_flux)
        serveur = demarrer(faux, 0)
        serveurs.append(serveur)
        return faux, serveur.socket.getsockname()[1]

    serveurs = []
    yield lancer
    for serveur in serveurs:
        serveur.shutdown()


def attendre(condition, delai_s=5.0):
    fin = time.monotonic() + delai_s
    while time.monotonic() < fin and not condition():
        time.sleep(0.05)
    return condition()


def test_lecteur_contre_le_faux_pf_fusion(faux_pf_fusion):
    faux, port = faux_pf_fusion()
    lecteur = ouvrir_entree(f"hackdrone:{port}", budget_iq_octets_s=10_000_000)
    lignes = lecteur.lire(0)
    [extrait] = lecteur.annexes()
    assert len(lignes) == 3 and extrait["type"] == "capture"
    assert extrait["format"] == "cs8" and extrait["analysis"]["family"] == "dji-ocusync"
    assert len(base64.b64decode(extrait["dataB64"])) == 200_000
    assert faux.demandes["/api/iq"] == 1 and faux.demandes["/api/iq/{id}/clip"] == 1


def test_lecteur_contre_un_faux_pf_fusion_ancien(faux_pf_fusion):
    _, port = faux_pf_fusion(ancien=True)
    lecteur = ouvrir_entree(f"hackdrone:{port}")
    lignes = [json.loads(ligne) for ligne in lecteur.lire(0)]
    assert len(lignes) == 3 and not any("analysis" in ligne for ligne in lignes)
    assert lecteur.annexes() == []
    with pytest.raises(RouteAbsente):
        lecture_chemins(f"http://127.0.0.1:{port}/api/state")("/api/iq")
    with pytest.raises(urllib.error.URLError):
        lecture_chemins("http://127.0.0.1:1/api/state")("/api/iq")


@pytest.mark.parametrize("sans_flux, mode", [(False, "WebSocket"), (True, "instantanés")])
def test_flux_continu_par_websocket_ou_par_instantanes(faux_pf_fusion, sans_flux, mode):
    faux, port = faux_pf_fusion(sans_flux=sans_flux)
    lecteur = ouvrir_entree(f"hackdrone:{port}")
    publies = []
    lecteur.brancher(publies.append)
    try:
        assert attendre(lambda: {"2g4", "5g8"} <= {message["band"] for message in publies[2:]})
        assert lecteur.decrire_flux().endswith(f"par {mode}")
    finally:
        lecteur.fermer()
    assert lecteur.flux is None and lecteur.flux_spectre.envoyes["5g8"] >= 2
    route = "/api/fft/snapshot" if sans_flux else "/ws/fft (abonnements)"
    assert faux.demandes[route] >= 1


def test_flux_coupe_ne_demarre_rien(faux_pf_fusion):
    faux, port = faux_pf_fusion()
    lecteur = ouvrir_entree(f"hackdrone:{port}", flux_spectre_hz=0)
    lecteur.brancher(lambda message: None)
    time.sleep(0.3)
    lecteur.fermer()
    assert faux.demandes["/ws/fft (abonnements)"] == 0 and "coupé" in lecteur.decrire_flux()


def test_flux_survit_a_un_pf_fusion_absent(caplog):
    with caplog.at_level("INFO", logger="largebande.hackdrone"):
        flux = FluxFft("http://127.0.0.1:1/api/state", lambda message: None, CadenceParBande(5.0), etiquette_de,
                       lecture_chemins("http://127.0.0.1:1/api/state"), reessai_flux_s=0.2)
        flux.demarrer()
        time.sleep(1.0)
        flux.arreter()
    assert sum("indisponible" in texte for texte in caplog.messages) == 1
    assert sum("aucun spectre" in texte for texte in caplog.messages) == 1
