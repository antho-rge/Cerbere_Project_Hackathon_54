import json
import re

import pytest
from jsonschema import Draft202012Validator

from identifier.catalogue import CHEMIN_CATALOGUE, CHEMIN_SCHEMA, fiches

IDS_ATTENDUS = {
    "dji-ocusync1", "dji-ocusync2", "dji-ocusync3", "dji-o4", "dji-lightbridge", "dji-droneid", "dji-wifi", "ryze-tello",
    "parrot-ardrone", "parrot-bebop", "parrot-anafi", "autel-skylink", "wifi-jouet", "video-analogique-58",
    "dji-fpv-numerique", "walksnail-avatar", "hdzero", "remoteid-ble4", "remoteid-ble5-lr", "remoteid-wifi-beacon",
    "remoteid-wifi-nan", "mavlink", "elrs-24", "elrs-868", "crossfire",
}


@pytest.fixture(scope="module")
def catalogue() -> dict:
    return json.loads(CHEMIN_CATALOGUE.read_text(encoding="utf-8"))


def test_catalogue_respecte_le_schema(catalogue):
    schema = json.loads(CHEMIN_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    erreurs = sorted(Draft202012Validator(schema).iter_errors(catalogue), key=lambda erreur: list(erreur.path))
    assert not erreurs, "\n".join(f"{list(erreur.path)} : {erreur.message}" for erreur in erreurs[:10])


def test_identifiants_uniques_et_complets():
    identifiants = [fiche["id"] for fiche in fiches()]
    assert len(identifiants) == len(set(identifiants))
    assert IDS_ATTENDUS <= set(identifiants)


def test_renvois_voir_aussi_existent():
    identifiants = {fiche["id"] for fiche in fiches()}
    orphelins = {(fiche["id"], cible) for fiche in fiches() for cible in fiche["voirAussi"] if cible not in identifiants}
    assert not orphelins


def test_motifs_de_ssid_compilent():
    for fiche in fiches():
        for motif in fiche["empreintes"]["wifi"]["ssidMotifs"]:
            re.compile(motif)


def test_intervalles_croissants():
    for fiche in fiches():
        for bande in fiche["bandes"]:
            assert bande["basMHz"] <= bande["hautMHz"], fiche["id"]
        for signature in fiche["empreintes"]["sdr"]:
            for cle in ("largeurMHz", "cadenceMs", "dureeRafaleMs"):
                if signature.get(cle):
                    assert signature[cle][0] <= signature[cle][1], (fiche["id"], cle)
            for bas, haut in signature["bandesMHz"]:
                assert bas <= haut, fiche["id"]


def test_une_fiche_de_confiance_haute_n_a_que_des_faiblesses_sourcees():
    for fiche in fiches():
        if fiche["confiance"] == "haute":
            assert all(faiblesse["verification"] != "non vérifié" for faiblesse in fiche["faiblesses"]), fiche["id"]


def test_tout_point_non_verifie_est_declare():
    for fiche in fiches():
        douteux = [d for d in fiche["decodable"] if d["verification"] == "non vérifié"]
        douteux += [f for f in fiche["faiblesses"] if f["verification"] == "non vérifié"]
        if douteux:
            assert fiche["nonVerifie"] or fiche["confiance"] != "haute", fiche["id"]


def test_cadre_legal_present(catalogue):
    assert "brouillage" in catalogue["cadre"] and "équipe" in catalogue["cadre"]
