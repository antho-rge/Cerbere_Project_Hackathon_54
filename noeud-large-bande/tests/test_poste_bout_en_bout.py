import asyncio
import json
import socket

import websockets

from largebande.client import Client
from largebande.config import Config, TypeSource, avec_acces_resolu
from serveur_bouchon import ServeurBouchon, lire_point
from tests.test_bout_en_bout import port_libre

JETON = "Jeton-Essai-42"


async def faire_tourner(config: Config, serveur: ServeurBouchon, duree_s: float, pendant=None) -> Client:
    port = int(config.serveur.rsplit(":", 1)[1].split("/")[0])
    async with websockets.serve(serveur.accueillir, "127.0.0.1", port, max_size=None):
        client = Client(config)
        execution = asyncio.create_task(client.executer())
        if pendant is not None:
            await pendant(client)
        await asyncio.sleep(duree_s)
        client.arret.set()
        await asyncio.wait_for(execution, 10)
    return client


def config_externe(tmp_path, port_ws: int, port_udp: int, jeton: str | None) -> Config:
    return Config(serveur=f"http://127.0.0.1:{port_ws}/?jeton={jeton}" if jeton else f"ws://127.0.0.1:{port_ws}/ws",
                  nom="Toit nord", noeud_id="n-poste", source=TypeSource.EXTERNE,
                  entree_externe=f"udp:{port_udp}", fichier_point_capture=str(tmp_path / "point.json"))


async def envoyer_detections(port_udp: int) -> None:
    await asyncio.sleep(1.0)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as prise:
        for ligne in ['{"freq": 2444.5, "label": "DJI O3", "snr": 25, "rssi": -60}', "illisible",
                      '{"freq_mhz": 2420, "type": "elrs", "snr": 18}']:
            prise.sendto(ligne.encode(), ("127.0.0.1", port_udp))


def test_jeton_point_de_capture_et_source_externe(tmp_path):
    port_ws, port_udp = port_libre(), port_libre()
    serveur = ServeurBouchon(avec_scenario=True, jeton=JETON, point=lire_point("48.81019,7.83826,Toit nord"),
                             types_attendus=("hello", "ping", "detection"), exige_dji=True)
    config = avec_acces_resolu(config_externe(tmp_path, port_ws, port_udp, JETON))

    async def pendant(client):
        await envoyer_detections(port_udp)

    client = asyncio.run(faire_tourner(config, serveur, 2.0, pendant))
    assert serveur.bilan() and serveur.refus == 0
    hello = serveur.hellos[0]
    assert hello["token"] == JETON and hello["caps"]["sdr"] == "externe" and hello["caps"]["iq"] is False
    assert client.moteur.illisibles == 1
    assert {"dji", "elrs"} <= set(serveur.signatures)
    garde = json.loads((tmp_path / "point.json").read_text(encoding="utf-8"))
    assert garde["targetNodeId"] == "n-poste" and garde["name"] == "Toit nord"

    serveur_sans_point = ServeurBouchon(avec_scenario=False, jeton=JETON, types_attendus=("hello",), exige_dji=False)
    relance = asyncio.run(faire_tourner(config, serveur_sans_point, 1.0))
    assert relance.poste.est_connu and relance.poste.point.lat == 48.81019
    assert serveur_sans_point.hellos[0]["caps"]["antenna"]["kind"] == "omni"


def test_hello_sans_jeton_refuse(tmp_path):
    port_ws, port_udp = port_libre(), port_libre()
    serveur = ServeurBouchon(avec_scenario=False, jeton=JETON, types_attendus=("hello",), exige_dji=False)
    config = avec_acces_resolu(config_externe(tmp_path, port_ws, port_udp, None))
    client = asyncio.run(faire_tourner(config, serveur, 1.5))
    assert serveur.refus >= 1 and not serveur.hellos
    assert client.refus and client.refus.startswith("jeton refusé")
