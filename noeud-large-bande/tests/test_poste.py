import tomllib

from largebande.config import charger
from largebande.poste import preparer


def repondre(reponses):
    restantes = iter(reponses)
    return lambda question: next(restantes)


def test_premier_lancement_ecrit_une_configuration_relisible(tmp_path):
    chemin = tmp_path / "poste.toml"
    preparer(chemin, repondre(["ftp://mauvais", "https://carte.exemple.fr/?jeton=Abc-123456", "Toit d'en \"haut\"",
                               "48,81 7", "48.81019, 7.83826", "radio", "externe", "hackdrone:8001"]))
    valeurs = tomllib.loads(chemin.read_text(encoding="utf-8"))
    assert valeurs["nom"] == "Toit d'en \"haut\"" and valeurs["source"] == "externe"
    assert valeurs["entree_externe"] == "hackdrone:8001" and valeurs["noeud_id"].startswith("n-")
    assert valeurs["position"] == "48.81019, 7.83826"
    config = charger(str(chemin), {})
    assert config.serveur == "wss://carte.exemple.fr/ws" and config.jeton == "Abc-123456"


def test_jeton_demande_si_absent_de_l_adresse(tmp_path):
    chemin = tmp_path / "poste.toml"
    preparer(chemin, repondre(["http://10.0.0.2:8780/", "Sec-987654", "", "", "rsa", "C:\\Tek\\x64"]))
    config = charger(str(chemin), {})
    assert config.position_fixe is None
    assert config.jeton == "Sec-987654" and config.serveur == "ws://10.0.0.2:8780/ws"
    assert config.nom.startswith("PC ") and config.dossier_rsa == "C:\\Tek\\x64"
