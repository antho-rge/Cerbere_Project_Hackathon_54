from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter

import websockets

from largebande.recepteurs.synthetique import azimut_rotation

CADENCE_POSE_S = 0.2


async def simuler(url: str, noeud_id: str, rotation_deg_s: float, duree_s: float, lat: float, lon: float) -> Counter:
    compte: Counter = Counter()
    async with websockets.connect(url, max_size=None) as prise:
        await prise.send(json.dumps({"type": "hello", "nodeId": noeud_id, "name": "Téléphone simulé", "kind": "phone",
                                     "caps": {"radios": []}}))

        async def poser() -> None:
            while True:
                azimut = azimut_rotation(rotation_deg_s, time.time())
                await prise.send(json.dumps({"type": "pose", "nodeId": noeud_id, "t": int(time.time() * 1000),
                                             "lat": lat, "lon": lon, "accM": 4, "headingDeg": azimut,
                                             "aimAxis": "top", "aimAzimuthDeg": azimut, "pitchDeg": 0}))
                await asyncio.sleep(CADENCE_POSE_S)

        async def ecouter() -> None:
            async for texte in prise:
                message = json.loads(texte)
                compte[message.get("type")] += 1
                if message.get("type") == "feed" and compte["feed"] % 20 == 1:
                    niveaux = message.get("samplesDb") or [None]
                    print(f"feed de {message['nodeId']} : {len(niveaux)} échantillons, dernier {niveaux[-1]} dB, "
                          f"plancher {message.get('noiseFloorDb')} dB, cap actuel {azimut_rotation(rotation_deg_s, time.time()):.0f}°")

        taches = [asyncio.create_task(poser()), asyncio.create_task(ecouter())]
        await asyncio.sleep(duree_s)
        for tache in taches:
            tache.cancel()
    return compte


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Téléphone simulé : envoie un cap qui tourne et compte les feeds")
    analyseur.add_argument("--serveur", default="ws://127.0.0.1:8793/ws")
    analyseur.add_argument("--id", default="n-tel1")
    analyseur.add_argument("--rotation", type=float, default=12.0, help="°/s, même valeur que le nœud synthétique")
    analyseur.add_argument("--duree", type=float, default=60)
    analyseur.add_argument("--lat", type=float, default=48.6921)
    analyseur.add_argument("--lon", type=float, default=6.1844)
    options = analyseur.parse_args()
    compte = asyncio.run(simuler(options.serveur, options.id, options.rotation, options.duree, options.lat, options.lon))
    print("=== messages reçus par le téléphone :", dict(compte))


if __name__ == "__main__":
    principal()
