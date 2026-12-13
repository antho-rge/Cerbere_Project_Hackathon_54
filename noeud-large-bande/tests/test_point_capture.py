import json

import pytest

from largebande.point_capture import MagasinPoint, PointDuPoste, PointIllisible, chemin_par_defaut

POINT = {"targetNodeId": "n-hk01", "name": "Toit nord", "lat": 48.81019, "lon": 7.83826, "altM": 162, "accM": 3.2,
         "aimAzimuthDeg": None, "antenna": {"kind": "omni", "gainDbi": 3, "beamwidthDeg": 360, "frontBackDb": 0},
         "antennaLabel": "MARS MA-WO-UWB", "markedBy": "t-4202", "markedT": 1797080743203}


def poste(tmp_path):
    return PointDuPoste(MagasinPoint(tmp_path / "point.json", "n-hk01"), "Toit nord")


def test_point_recu_garde_puis_relu(tmp_path):
    premier = poste(tmp_path)
    assert not premier.est_connu
    assert "choisir « Toit nord »" in premier.consigne_attente()
    assert premier.recevoir(POINT)
    assert json.loads((tmp_path / "point.json").read_text(encoding="utf-8"))["lat"] == 48.81019
    relu = poste(tmp_path)
    assert relu.est_connu and relu.point.nom == "Toit nord" and relu.antenne["kind"] == "omni"
    assert "MARS MA-WO-UWB" in relu.point.decrire() and "± 3.2 m" in relu.point.decrire()


def test_point_identique_ignore_et_effacement(tmp_path):
    etat = poste(tmp_path)
    etat.recevoir(POINT)
    assert not etat.recevoir(dict(POINT))
    assert etat.recevoir(None)
    assert not (tmp_path / "point.json").exists() and not etat.est_connu
    assert not etat.recevoir(None)


@pytest.mark.parametrize("abime", [
    {**POINT, "targetNodeId": "n-autre"},
    {**POINT, "lat": 123.0},
    {**POINT, "name": ""},
    "pas un objet",
])
def test_point_refuse(tmp_path, abime):
    etat = poste(tmp_path)
    with pytest.raises(PointIllisible):
        etat.recevoir(abime)
    assert not etat.est_connu


def test_fichier_abime_ignore(tmp_path):
    (tmp_path / "point.json").write_text("{pas du json", encoding="utf-8")
    assert not poste(tmp_path).est_connu


def test_fichier_a_cote_de_la_configuration(tmp_path):
    chemin = chemin_par_defaut(str(tmp_path / "poste.toml"), "n-hk01")
    assert chemin == tmp_path.resolve() / "point-de-capture-n-hk01.json"
