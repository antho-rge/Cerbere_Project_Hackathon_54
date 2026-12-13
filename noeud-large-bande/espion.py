from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter

import websockets


def resumer_etat(etat: dict, noeuds_suivis: set[str] | None) -> list[str]:
    lignes = []
    for noeud in etat.get("nodes", []):
        if noeuds_suivis and noeud.get("nodeId") not in noeuds_suivis:
            continue
        lignes.append(f"  nœud {noeud.get('nodeId')} « {noeud.get('name')} » classe={noeud.get('agentClass')} "
                      f"mode={noeud.get('mode')} tâche={noeud.get('taskCenterHz')} rssi={noeud.get('rssiDb')} "
                      f"plancher={noeud.get('noiseFloorDb')} horloge={noeud.get('clockOffsetMs')} "
                      f"en ligne={noeud.get('online')}")
    for piste in etat.get("tracks", []):
        lignes.append(f"  piste {piste.get('trackId')} {piste.get('signature')} {piste.get('freqHz', 0) / 1e6:.1f} MHz "
                      f"statut={piste.get('status')} détectée par {piste.get('detectedBy')} "
                      f"confirmée par {piste.get('confirmedBy')} iq={piste.get('iqNodeId')} "
                      f"relèvements={len(piste.get('bearings') or [])}")
    return lignes


async def espionner(url: str, duree_s: float, noeuds_suivis: set[str] | None, sortie_json: str | None) -> dict:
    bilan: dict = {"types": Counter(), "pistes": {}, "noeuds": {}, "evenements": []}
    async with websockets.connect(url, max_size=None) as prise:
        await prise.send(json.dumps({"type": "hello", "nodeId": "espion-large-bande", "name": "espion",
                                     "kind": "ui", "caps": {}}))
        fin = asyncio.get_running_loop().time() + duree_s
        dernier_affichage = 0.0
        dernier_etat = None
        while (reste := fin - asyncio.get_running_loop().time()) > 0:
            try:
                texte = await asyncio.wait_for(prise.recv(), timeout=reste)
            except asyncio.TimeoutError:
                break
            message = json.loads(texte)
            bilan["types"][message.get("type")] += 1
            if message.get("type") == "feed":
                bilan.setdefault("feeds", Counter())[message.get("nodeId")] += 1
            if message.get("type") != "state":
                continue
            dernier_etat = message
            for piste in message.get("tracks", []):
                bilan["pistes"][piste["trackId"]] = piste
            for noeud in message.get("nodes", []):
                bilan["noeuds"][noeud["nodeId"]] = noeud
            for evenement in message.get("events", []) or []:
                texte_evt = evenement.get("text") if isinstance(evenement, dict) else str(evenement)
                if texte_evt and texte_evt not in bilan["evenements"]:
                    bilan["evenements"].append(texte_evt)
                    print(f"  événement : {texte_evt}")
            maintenant = asyncio.get_running_loop().time()
            if maintenant - dernier_affichage > 5:
                dernier_affichage = maintenant
                print(f"--- état à t={message.get('t')}")
                print("\n".join(resumer_etat(message, noeuds_suivis)))
    if sortie_json and dernier_etat:
        with open(sortie_json, "w", encoding="utf-8") as fichier:
            json.dump(dernier_etat, fichier, ensure_ascii=False, indent=1)
    return bilan


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Client ui espion : affiche nœuds, pistes et événements")
    analyseur.add_argument("--serveur", default="ws://127.0.0.1:8793/ws")
    analyseur.add_argument("--duree", type=float, default=40)
    analyseur.add_argument("--noeuds", help="liste d'identifiants séparés par des virgules")
    analyseur.add_argument("--json", help="écrit le dernier state reçu dans ce fichier")
    options = analyseur.parse_args()
    suivis = set(options.noeuds.split(",")) if options.noeuds else None
    bilan = asyncio.run(espionner(options.serveur, options.duree, suivis, options.json))
    print("=== bilan espion ===")
    print("  messages reçus :", dict(bilan["types"]))
    print("  feeds par nœud :", dict(bilan.get("feeds", {})))
    for piste in bilan["pistes"].values():
        print(f"  piste {piste['trackId']} {piste['signature']} {piste['freqHz'] / 1e6:.1f} MHz statut={piste.get('status')}"
              f" confirmée par {piste.get('confirmedBy')} iq={piste.get('iqNodeId')}")
    sys.exit(0 if any(p.get("signature") == "dji" for p in bilan["pistes"].values()) else 1)


if __name__ == "__main__":
    principal()
