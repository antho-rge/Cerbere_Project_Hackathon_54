from __future__ import annotations

import argparse
import asyncio
import os
import random
import time
import uuid
from pathlib import Path

from noeud import protocole
from noeud.agregateur import Agregateur
from noeud.ordres import FOLLOW_MAC, IDENTIFY, LOCK_CHANNEL, WATCH_BAND, Contexte, Executant
from noeud.simulation import distance_m, offset, rssi_at, scenario
from noeud.sortie import make_output

DEFAULT_LAT = 48.6921
DEFAULT_LON = 6.1844
ORDER_TICK_S = 0.25
TOKEN_VARIABLE = "NOEUD_JETON"
MONITOR_ORDERS = (LOCK_CHANNEL, WATCH_BAND, FOLLOW_MAC, IDENTIFY)
FIXED_CHANNEL_ORDERS = (FOLLOW_MAC, IDENTIFY)
SCAN_ORDERS = (WATCH_BAND, FOLLOW_MAC, IDENTIFY)
DEFAULT_ORDERS = (IDENTIFY,)


async def send_pose_forever(output, node_id: str, lat: float, lon: float) -> None:
    while True:
        await output.send(protocole.pose(node_id, output.clock(), lat, lon, None))
        await asyncio.sleep(5)


async def simulate(agregateur: Agregateur, output, args) -> None:
    rng = random.Random(args.graine)
    drones, access_points = scenario(args.lat, args.lon, args.usurpation)
    start = time.time()
    counter = 0
    while args.duree is None or time.time() - start < args.duree:
        elapsed = time.time() - start
        counter = (counter + 1) % 256
        for drone in drones:
            true_lat, true_lon, _ = drone.true_position(elapsed)
            rssi = rssi_at(distance_m(args.lat, args.lon, true_lat, true_lon), rng)
            for frame in drone.frames(elapsed, int(time.time()), counter):
                for message in agregateur.remote_id_frame(frame, rssi, output.clock()):
                    await output.send(message)
        for point in access_points:
            lat, lon = offset(args.lat, args.lon, point.north_m, point.east_m)
            rssi = rssi_at(distance_m(args.lat, args.lon, lat, lon), rng)
            for message in agregateur.access_point(point.bssid, point.ssid, point.channel, rssi, output.clock()):
                await output.send(message)
        await asyncio.sleep(args.periode)


async def run(args) -> None:
    if args.mode in ("balise", "exemples"):
        await dispatch(args, None, None, None)
        return
    node_id = args.node_id or f"n-{uuid.uuid4().hex[:4]}"
    output = make_output(args.serveur, args.echo)
    agregateur = Agregateur(node_id)
    executant = Executant(Contexte(node_id, agregateur), orders_of(args))
    await output.start(protocole.hello(node_id, args.nom, radios_of(args), args.apparie, antenna=antenna_of(args),
                                       orders=list(executant.supported), token=args.jeton))
    output.order_handler = lambda order: executant.receive(order, output.clock())
    output.task_handler = executant.remember_task
    background = [asyncio.create_task(tick_orders(executant, output))]
    if args.position or args.mode == "simule":
        background.append(asyncio.create_task(send_pose_forever(output, node_id, args.lat, args.lon)))
    try:
        await dispatch(args, agregateur, output, executant)
    finally:
        for task in background:
            task.cancel()
        for message in executant.stop_all():
            await output.send(message)
        await output.close()


async def tick_orders(executant: Executant, output) -> None:
    while True:
        for message in executant.tick(output.clock()):
            await output.send(message)
        await asyncio.sleep(ORDER_TICK_S)


def orders_of(args) -> tuple[str, ...]:
    if args.mode == "moniteur":
        return FIXED_CHANNEL_ORDERS if args.canal_fixe else MONITOR_ORDERS
    if args.mode == "rejeu-pcap":
        return MONITOR_ORDERS
    if args.mode in ("windows", "rejeu-netsh"):
        return SCAN_ORDERS
    return DEFAULT_ORDERS


def radios_of(args) -> list[str]:
    if args.mode == "windows":
        return ["wifi"] if args.sans_ble else ["wifi", "ble"]
    if args.mode == "moniteur" and args.avec_ble:
        return ["wifi", "wifi-monitor", "ble"]
    if args.mode in ("moniteur", "rejeu-pcap"):
        return ["wifi", "wifi-monitor"]
    fixed = {"simule": ["ble", "wifi"], "ble": ["ble"], "wifi": ["wifi"], "serie": ["ble", "wifi"],
             "rejoue": ["ble", "wifi"], "rejeu-netsh": ["wifi"]}
    return fixed[args.mode]


def antenna_of(args) -> dict | None:
    if not args.antenne_directive:
        return None
    return protocole.directive_antenna(args.gain_dbi, args.ouverture_deg, args.avant_arriere_db)


def monitor_analyser(agregateur: Agregateur, output, args, executant: Executant):
    from noeud.moniteur import AnalyseurTrames
    from noeud.pisteur import Pisteur
    output.derives_amplitude = False
    analyseur = AnalyseurTrames(agregateur, Pisteur(agregateur.node_id, args.cible))
    analyseur.observers.append(executant.observe)
    executant.contexte.pisteur = analyseur.pisteur
    return analyseur


async def dispatch(args, agregateur: Agregateur, output, executant: Executant | None) -> None:
    if args.mode == "exemples":
        from noeud.exemples import write_examples
        for path in write_examples(Path(args.dossier)):
            print(path)
        return
    if args.mode == "windows":
        from noeud.pc import run_windows
        await run_windows(agregateur, output, args, executant.observe)
        return
    if args.mode == "rejeu-netsh":
        from noeud.pc import replay_netsh
        await replay_netsh(agregateur, output, args.fichier, args.periode, executant.observe)
        return
    if args.mode == "rejeu-pcap":
        from noeud.pc import replay_pcap
        from noeud.sauts import PlanDeSauts
        executant.contexte.radio = PlanDeSauts()
        analyseur = monitor_analyser(agregateur, output, args, executant)
        await replay_pcap(analyseur, output, args.fichier, args.vitesse, args.tours)
        return
    if args.mode == "moniteur":
        from noeud.pc import monitor_plan, run_monitor
        plan = monitor_plan(args)
        executant.contexte.radio = None if args.canal_fixe else plan
        await run_monitor(monitor_analyser(agregateur, output, args, executant), output, args, plan)
        return
    await dispatch_legacy(args, agregateur, output)


async def dispatch_legacy(args, agregateur: Agregateur, output) -> None:
    if args.mode == "simule":
        await simulate(agregateur, output, args)
    elif args.mode == "ble":
        from noeud.ble import scan_ble
        await scan_ble(agregateur, output, args.duree)
    elif args.mode == "wifi":
        from noeud.wifi_macos import scan_wifi
        await scan_wifi(agregateur, output, args.periode, args.tours)
    elif args.mode == "serie":
        from noeud.pont_serie import bridge_serial
        await bridge_serial(agregateur, output, args.port)
    elif args.mode == "balise":
        from noeud.balise import drive_beacon
        await drive_beacon(args.port, args.lat, args.lon, args.decalage_nord, args.decalage_est, args.rayon, args.duree)
    elif args.mode == "rejoue":
        from noeud.pont_serie import replay_file
        await replay_file(agregateur, output, args.fichier, args.periode)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="noeud-rid", description="Nœud sans SDR : Remote ID et drones Wi-Fi")
    root.add_argument("--serveur", help="URL WebSocket, ex. ws://localhost:8080/ws (sinon JSON sur la sortie standard)")
    root.add_argument("--node-id", help="identifiant du nœud (sinon tiré au hasard)")
    root.add_argument("--jeton", default=os.environ.get(TOKEN_VARIABLE),
                      help=f"jeton du serveur (hello.token), ou variable {TOKEN_VARIABLE}")
    root.add_argument("--nom", default="RID")
    root.add_argument("--apparie", help="nodeId du téléphone qui donne la pose")
    root.add_argument("--position", action="store_true", help="envoie une pose fixe --lat/--lon toutes les 5 s")
    root.add_argument("--lat", type=float, default=DEFAULT_LAT)
    root.add_argument("--lon", type=float, default=DEFAULT_LON)
    root.add_argument("--echo", action="store_true", help="recopie les messages envoyés sur stderr")
    root.add_argument("--antenne-directive", action="store_true", help="annonce une antenne directive dans hello")
    root.add_argument("--gain-dbi", type=float, default=9.0)
    root.add_argument("--ouverture-deg", type=float, default=60.0)
    root.add_argument("--avant-arriere-db", type=float, default=18.0)
    modes = root.add_subparsers(dest="mode", required=True)
    simule = modes.add_parser("simule", help="drones simulés, aucun matériel")
    simule.add_argument("--duree", type=float)
    simule.add_argument("--periode", type=float, default=0.5)
    simule.add_argument("--usurpation", action="store_true", help="ajoute un drone qui annonce une fausse position")
    simule.add_argument("--graine", type=int, default=54)
    ble = modes.add_parser("ble", help="scan BLE Remote ID avec bleak")
    ble.add_argument("--duree", type=float)
    wifi = modes.add_parser("wifi", help="scan Wi-Fi macOS (CoreWLAN)")
    wifi.add_argument("--periode", type=float, default=5.0)
    wifi.add_argument("--tours", type=int)
    serie = modes.add_parser("serie", help="pont série ESP32 vers le serveur")
    serie.add_argument("--port", required=True)
    rejoue = modes.add_parser("rejoue", help="rejoue un fichier de lignes JSON de l'ESP32")
    rejoue.add_argument("fichier")
    rejoue.add_argument("--periode", type=float, default=0.0)
    balise = modes.add_parser("balise", help="pilote l'ESP32 rid_balise_test (cible de test BLE)")
    balise.add_argument("--port", help="port série de l'ESP32 (sinon lignes sur la sortie standard)")
    balise.add_argument("--decalage-nord", type=float, default=0.0, help="décalage de la position annoncée, en m")
    balise.add_argument("--decalage-est", type=float, default=0.0)
    balise.add_argument("--rayon", type=float, default=0.0, help="rayon du cercle annoncé, 0 = fixe")
    balise.add_argument("--duree", type=float)
    windows = modes.add_parser("windows", help="PC Windows sans carte spéciale : netsh + Remote ID Bluetooth")
    windows.add_argument("--periode", type=float, default=2.0, help="pause entre deux tours, en s")
    windows.add_argument("--attente", type=float, default=4.0, help="délai entre la demande de scan et la lecture")
    windows.add_argument("--tours", type=int)
    windows.add_argument("--source", choices=["netsh", "wlanapi"], default="netsh",
                         help="wlanapi lit aussi les éléments d'information (Remote ID en balise), non essayé")
    windows.add_argument("--sans-ble", action="store_true")
    moniteur = modes.add_parser("moniteur", help="Linux, carte en mode moniteur (Alfa AWUS036AXML)")
    moniteur.add_argument("--interface", default="mon0")
    moniteur.add_argument("--canaux-24", help="ex. 1,6,11")
    moniteur.add_argument("--canaux-5", help="ex. 149,153,157,161,165,36,40,44,48")
    moniteur.add_argument("--canal-fixe", type=int, help="pas de saut de canaux")
    moniteur.add_argument("--cible", help="adresse MAC suivie en continu (flux d'amplitude pour le relèvement)")
    moniteur.add_argument("--enregistre", help="écrit les trames capturées dans ce fichier pcap")
    moniteur.add_argument("--duree", type=float)
    moniteur.add_argument("--avec-ble", action="store_true",
                          help="ajoute le Remote ID Bluetooth (puce interne, bleak)")
    rejeu_pcap = modes.add_parser("rejeu-pcap", help="relit un pcap radiotap (moniteur sans matériel)")
    rejeu_pcap.add_argument("fichier")
    rejeu_pcap.add_argument("--vitesse", type=float, default=1.0, help="1 = temps réel, 0 = au plus vite")
    rejeu_pcap.add_argument("--tours", type=int, default=1)
    rejeu_pcap.add_argument("--cible", help="adresse MAC suivie en continu")
    rejeu_netsh = modes.add_parser("rejeu-netsh", help="relit une sortie netsh enregistrée")
    rejeu_netsh.add_argument("fichier")
    rejeu_netsh.add_argument("--periode", type=float, default=2.0)
    exemples = modes.add_parser("exemples", help="fabrique les fichiers d'exemple (pcap, netsh fr/en)")
    exemples.add_argument("--dossier", default=str(Path(__file__).resolve().parent.parent / "vecteurs"))
    return root


def principal() -> None:
    try:
        asyncio.run(run(parser().parse_args()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    principal()
