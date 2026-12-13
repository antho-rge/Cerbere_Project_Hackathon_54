from __future__ import annotations

import asyncio
import importlib.util
import socket
import sys
import time

from noeud.agregateur import Agregateur
from noeud.annuaire import Observation
from noeud.drones_wifi import channel_to_hz
from noeud.moniteur import AnalyseurTrames
from noeud.netsh import decode_console, parse_netsh, run_netsh, split_rounds
from noeud.pcap import LINKTYPE_RADIOTAP, PcapWriter, read_packets
from noeud.pisteur import AmplitudeRequest, Pisteur
from noeud.sauts import DEFAULT_2G, DEFAULT_5G, PlanDeSauts, build_cycle, parse_channels
from noeud.wlanapi import WlanBss, open_client
from remoteid.astm import DecodeError
from remoteid.dji_wifi import find_dji_droneid
from remoteid.transports import decode_information_elements

ETH_P_ALL = 0x0003
RECEIVE_BUFFER = 65535
RECEIVE_TIMEOUT_S = 0.1
STATS_PERIOD_S = 10.0
REFUSED_CHANNEL_PAUSE_S = 0.01


def ignore_observation(observation: Observation) -> None:
    return None


def netsh_round_messages(agregateur: Agregateur, text: str, t: int, observe=ignore_observation) -> list[dict]:
    outgoing = []
    for network in parse_netsh(text):
        observe(Observation(network.bssid, network.channel, network.freq_hz, network.rssi_dbm, t, "netsh",
                            network.ssid))
        outgoing += agregateur.access_point(network.bssid, network.ssid, network.channel, network.rssi_dbm, t,
                                            network.freq_hz)
    return outgoing


def wlan_bss_messages(agregateur: Agregateur, network: WlanBss, t: int, observe=ignore_observation) -> list[dict]:
    observe(Observation(network.bssid, network.channel, network.freq_hz, network.rssi_dbm, t, "wlanapi", network.ssid))
    outgoing = []
    try:
        remote = decode_information_elements(network.information_elements, network.bssid)
    except DecodeError:
        remote = None
    if remote is not None:
        outgoing += agregateur.remote_id_frame(remote, network.rssi_dbm, t)
    dji = find_dji_droneid(network.information_elements)
    if dji is not None:
        outgoing += agregateur.dji_droneid(dji, network.bssid, network.freq_hz, network.rssi_dbm, t)
    outgoing += agregateur.access_point(network.bssid, network.ssid, network.channel, network.rssi_dbm, t,
                                        network.freq_hz)
    return outgoing


async def send_all(output, messages: list[dict]) -> None:
    for message in messages:
        await output.send(message)


def bleak_available() -> bool:
    return importlib.util.find_spec("bleak") is not None


def start_ble_scan(agregateur: Agregateur, output) -> list[asyncio.Task]:
    if not bleak_available():
        sys.stderr.write("bleak absent : pas de Remote ID Bluetooth (uv pip install -e '.[ble]')\n")
        return []
    from noeud.ble import scan_ble
    return [asyncio.create_task(scan_ble(agregateur, output, None))]


async def run_windows(agregateur: Agregateur, output, args, observe=ignore_observation) -> None:
    background = [] if args.sans_ble else start_ble_scan(agregateur, output)
    client = open_client() if sys.platform == "win32" else None
    if client is None:
        sys.stderr.write("wlanapi indisponible : pas de déclenchement de scan, netsh lit le cache de Windows\n")
    source = args.source if client else "netsh"
    done = 0
    try:
        while args.tours is None or done < args.tours:
            if client:
                started = await asyncio.to_thread(client.trigger_scan)
                sys.stderr.write(f"scan Wi-Fi demandé sur {started} interface(s)\n")
                await asyncio.sleep(args.attente)
            if source == "wlanapi":
                networks = await asyncio.to_thread(client.bss_list)
                sys.stderr.write(f"wlanapi : {len(networks)} points d'accès\n")
                for network in networks:
                    await send_all(output, wlan_bss_messages(agregateur, network, output.clock(), observe))
            else:
                text = await asyncio.to_thread(run_netsh)
                found = parse_netsh(text)
                sys.stderr.write(f"netsh : {len(found)} points d'accès\n")
                if not found and text.strip():
                    sys.stderr.write(text[:400] + "\n")
                await send_all(output, netsh_round_messages(agregateur, text, output.clock(), observe))
            done += 1
            await asyncio.sleep(args.periode)
    finally:
        for task in background:
            task.cancel()
        if client:
            client.close()


async def replay_netsh(agregateur: Agregateur, output, path: str, period_s: float,
                       observe=ignore_observation) -> None:
    with open(path, "rb") as source:
        rounds = split_rounds(decode_console(source.read()))
    for text in rounds:
        await send_all(output, netsh_round_messages(agregateur, text, output.clock(), observe))
        await asyncio.sleep(period_s)


def amplitude_request(output) -> AmplitudeRequest | None:
    task = output.active_amplitude_task()
    return AmplitudeRequest(task.center_hz, task.span_hz, task.mac) if task else None


async def flush_tracker(pisteur: Pisteur, output) -> None:
    await send_all(output, pisteur.flush(amplitude_request(output), output.clock()))


async def replay_pcap(analyseur: AnalyseurTrames, output, path: str, speed: float, loops: int) -> None:
    for _ in range(loops):
        previous_ms = None
        with open(path, "rb") as stream:
            for packet in read_packets(stream):
                if speed > 0 and previous_ms is not None and packet.t_ms > previous_ms:
                    await asyncio.sleep((packet.t_ms - previous_ms) / 1000 / speed)
                previous_ms = packet.t_ms
                await send_all(output, analyseur.handle_packet(packet.data, packet.linktype, output.clock()))
                await flush_tracker(analyseur.pisteur, output)
    sys.stderr.write(analyseur.statistiques.summary() + "\n")


def open_monitor_socket(interface: str):
    if not hasattr(socket, "AF_PACKET"):
        sys.exit("le mode moniteur en direct demande Linux (socket AF_PACKET)")
    raw = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ALL))
    raw.bind((interface, 0))
    raw.settimeout(RECEIVE_TIMEOUT_S)
    return raw


def receive_batch(raw, limit: int = 256) -> list[bytes]:
    packets = []
    try:
        while len(packets) < limit:
            packets.append(raw.recv(RECEIVE_BUFFER))
    except (TimeoutError, socket.timeout, BlockingIOError):
        pass
    return packets


async def set_channel(interface: str, channel: int) -> bool:
    process = await asyncio.create_subprocess_exec(
        "iw", "dev", interface, "set", "channel", str(channel),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, error = await process.communicate()
    if process.returncode != 0:
        sys.stderr.write(f"iw set channel {channel} refusé : {error.decode(errors='replace').strip()}\n")
    return process.returncode == 0


async def hop_channels(interface: str, plan: PlanDeSauts, analyseur: AnalyseurTrames, output) -> None:
    while True:
        request = amplitude_request(output)
        target = analyseur.pisteur.target(request, output.clock()) if request or analyseur.pisteur.forced_target else None
        plan.lock(analyseur.channel_of_target(target))
        hop = plan.next_hop()
        if hop.channel in plan.refused:
            await asyncio.sleep(REFUSED_CHANNEL_PAUSE_S)
            continue
        if await set_channel(interface, hop.channel):
            analyseur.fallback_freq_hz = channel_to_hz(hop.channel)
        else:
            plan.refused.add(hop.channel)
        await asyncio.sleep(hop.dwell_ms / 1000)


async def run_monitor(analyseur: AnalyseurTrames, output, args, plan: PlanDeSauts) -> None:
    raw = open_monitor_socket(args.interface)
    writer = PcapWriter(open(args.enregistre, "wb")) if args.enregistre else None
    background = start_ble_scan(analyseur.agregateur, output) if args.avec_ble else []
    if not args.canal_fixe:
        background.append(asyncio.create_task(hop_channels(args.interface, plan, analyseur, output)))
    if args.canal_fixe:
        await set_channel(args.interface, args.canal_fixe)
        analyseur.fallback_freq_hz = channel_to_hz(args.canal_fixe)
    sys.stderr.write(f"capture sur {args.interface}, canaux {args.canal_fixe or plan.channels}\n")
    started = last_stats = time.monotonic()
    try:
        while args.duree is None or time.monotonic() - started < args.duree:
            for data in await asyncio.to_thread(receive_batch, raw):
                if writer:
                    writer.write(time.time() * 1000, data)
                await send_all(output, analyseur.handle_packet(data, LINKTYPE_RADIOTAP, output.clock()))
            await flush_tracker(analyseur.pisteur, output)
            if time.monotonic() - last_stats > STATS_PERIOD_S:
                last_stats = time.monotonic()
                sys.stderr.write(analyseur.statistiques.summary() + "\n")
    finally:
        for task in background:
            task.cancel()
        if writer:
            writer.close()
        raw.close()


def monitor_plan(args) -> PlanDeSauts:
    return PlanDeSauts(build_cycle(parse_channels(args.canaux_24) or DEFAULT_2G, parse_channels(args.canaux_5) or DEFAULT_5G))
