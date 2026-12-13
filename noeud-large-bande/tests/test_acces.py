import pytest

from largebande.acces import AdresseInvalide, analyser_adresse, masquer, masquer_adresse, resoudre_acces
from largebande.config import charger
from largebande.protocole import hello, valider


def test_adresse_de_la_carte_donne_websocket_et_jeton():
    acces = analyser_adresse("https://carte.exemple.fr/?jeton=Secret-1234")
    assert acces.serveur_ws == "wss://carte.exemple.fr/ws"
    assert acces.jeton == "Secret-1234"
    assert acces.adresse_carte == "https://carte.exemple.fr/?jeton=Secret-1234"


@pytest.mark.parametrize("adresse, attendu", [
    ("http://192.168.1.10:8780/", "ws://192.168.1.10:8780/ws"),
    ("http://192.168.1.10:8780", "ws://192.168.1.10:8780/ws"),
    ("ws://127.0.0.1:8793/ws", "ws://127.0.0.1:8793/ws"),
    ("wss://hote/ws?jeton=abc", "wss://hote/ws"),
    ("https://hote/carte/index.html?jeton=abc", "wss://hote/carte/ws"),
    ("hote.exemple.fr", "wss://hote.exemple.fr/ws"),
])
def test_adresses_acceptees(adresse, attendu):
    assert analyser_adresse(adresse).serveur_ws == attendu


def test_adresse_illisible_refusee_sans_montrer_le_jeton():
    with pytest.raises(AdresseInvalide) as erreur:
        analyser_adresse("ftp://hote/?jeton=TresSecret99")
    assert "TresSecret99" not in str(erreur.value)


def test_jeton_explicite_prioritaire_sur_celui_de_l_adresse():
    assert resoudre_acces("https://hote/?jeton=ancien", "nouveau").jeton == "nouveau"
    assert resoudre_acces("https://hote/?jeton=ancien", None).jeton == "ancien"


def test_jeton_jamais_affiche_en_entier():
    jeton = "AbCdEf123456"
    assert jeton not in masquer(jeton)
    assert masquer(None) == "aucun"
    assert "123" not in masquer("123")
    assert jeton not in masquer_adresse(f"https://hote/?jeton={jeton}")


def test_configuration_resout_l_adresse_et_le_jeton(tmp_path):
    fichier = tmp_path / "poste.toml"
    fichier.write_text('serveur = "https://hote:8443/?jeton=XyZ98765"\nnom = "Toit"\n', encoding="utf-8")
    config = charger(str(fichier), {})
    assert config.serveur == "wss://hote:8443/ws" and config.jeton == "XyZ98765"
    assert charger(str(fichier), {"jeton": "autre"}).jeton == "autre"


def test_hello_porte_le_jeton():
    message = hello("n-1", "Toit", None, {}, "XyZ98765")
    assert valider(message)["token"] == "XyZ98765"
    assert "token" not in hello("n-1", "Toit", None, {})
