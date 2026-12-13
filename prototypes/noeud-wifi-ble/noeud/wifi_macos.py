from __future__ import annotations

import asyncio
import sys

from noeud.agregateur import Agregateur
from remoteid.astm import DecodeError
from remoteid.transports import decode_information_elements


def load_corewlan():
    try:
        import CoreWLAN
    except ImportError:
        sys.exit("CoreWLAN manquant : uv pip install -e '.[macos]' (macOS uniquement)")
    return CoreWLAN


def request_location_permission() -> None:
    try:
        import CoreLocation
    except ImportError:
        return
    manager = CoreLocation.CLLocationManager.alloc().init()
    manager.requestWhenInUseAuthorization()
    manager.startUpdatingLocation()


def scan_once(interface) -> list[dict]:
    networks, error = interface.scanForNetworksWithName_error_(None, None)
    if error is not None:
        raise RuntimeError(str(error))
    found = []
    for network in networks or []:
        channel = network.wlanChannel()
        elements = network.informationElementData()
        found.append({
            "ssid": network.ssid(),
            "bssid": network.bssid(),
            "rssi": float(network.rssiValue()),
            "channel": int(channel.channelNumber()) if channel else None,
            "elements": bytes(elements) if elements else b"",
        })
    return found


async def scan_wifi(agregateur: Agregateur, output, period_s: float, rounds: int | None) -> None:
    corewlan = load_corewlan()
    request_location_permission()
    interface = corewlan.CWWiFiClient.sharedWiFiClient().interface()
    if interface is None:
        sys.exit("aucune interface Wi-Fi")
    done = 0
    while rounds is None or done < rounds:
        networks = await asyncio.to_thread(scan_once, interface)
        hidden = sum(1 for n in networks if n["bssid"] is None)
        sys.stderr.write(f"scan Wi-Fi : {len(networks)} réseaux, {hidden} sans BSSID (permission de localisation ?)\n")
        for network in networks:
            for message in messages_for(agregateur, network, output.clock()):
                await output.send(message)
        done += 1
        await asyncio.sleep(period_s)


def messages_for(agregateur: Agregateur, network: dict, t: int) -> list[dict]:
    bssid = network["bssid"] or f"cache:{network['ssid']}"
    outgoing = []
    try:
        frame = decode_information_elements(network["elements"], bssid)
    except DecodeError:
        frame = None
    if frame is not None:
        outgoing += agregateur.remote_id_frame(frame, network["rssi"], t)
    outgoing += agregateur.access_point(bssid, network["ssid"], network["channel"], network["rssi"], t)
    return outgoing
