import asyncio
import socket

import websockets

from noeud.client import Client
from noeud.config import Config
from serveur_bouchon import ServeurBouchon

DUREE_S = 14


def port_libre() -> int:
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


async def scenario_complet() -> ServeurBouchon:
    port = port_libre()
    serveur = ServeurBouchon(avec_scenario=True, bavard=False)
    async with websockets.serve(serveur.accueillir, "127.0.0.1", port, max_size=None):
        client = Client(Config(serveur=f"ws://127.0.0.1:{port}/ws", nom="Essai", apparie="n-91bc", graine=5))
        execution = asyncio.create_task(client.executer())
        await asyncio.sleep(DUREE_S)
        client.arret.set()
        await asyncio.wait_for(execution, 10)
    return serveur


def test_noeud_synthetique_parle_tout_le_protocole():
    serveur = asyncio.run(scenario_complet())
    assert serveur.bilan()
