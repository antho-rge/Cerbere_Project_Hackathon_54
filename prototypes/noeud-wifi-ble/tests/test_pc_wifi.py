import ctypes
import io
import json
import math
import struct
from pathlib import Path

import pytest

from noeud import protocole
from noeud.agregateur import Agregateur
from noeud.cli import parser, radios_of
from noeud.drones_wifi import channel_to_hz, classify_access_point, hz_to_channel, vendor_of_mac
from noeud.exemples import ANAFI_AZIMUTH_DEG, ANAFI_MAC, DURATION_S, EXAMPLE_NETWORKS, START_MS, build_frames, render_netsh
from noeud.ieee80211 import build_beacon, build_control, build_data, parse_header
from noeud.moniteur import AnalyseurTrames
from noeud.netsh import decode_console, parse_netsh, quality_to_dbm, split_rounds
from noeud.pc import netsh_round_messages, wlan_bss_messages
from noeud.pcap import LINKTYPE_RADIOTAP, PcapWriter, read_packets
from noeud.pisteur import AmplitudeRequest, Pisteur
from noeud.radiotap import RadiotapError, build_radiotap, parse_radiotap
from noeud.sauts import LOCKED_SOCIAL_EVERY, SOCIAL_CHANNEL, PlanDeSauts, build_cycle, parse_channels
from noeud.wlanapi import WlanBssEntry, parse_bss_list
from remoteid.dji_wifi import build_dji_element, decode_dji_vendor_body, find_dji_droneid

VECTORS = json.loads((Path(__file__).parent.parent / "vecteurs" / "vectors.json").read_text())

NETSH_EN = """
Interface name : Wi-Fi
There are 3 networks currently visible.

SSID 1 : TELLO-5A1B2C
    Network type            : Infrastructure
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : 60:60:1f:12:34:56
         Signal             : 82%
         Radio type         : 802.11n
         Band               : 2.4 GHz
         Channel            : 6
         Basic rates (Mbps) : 1 2 5.5 11
         Other rates (Mbps) : 6 9 12 18 24 36 48 54

SSID 2 : Livebox-1234
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : 3c:90:66:55:44:33
         Signal             : 99%
         Radio type         : 802.11ax
         Band               : 2.4 GHz
         Channel            : 11
         Connected Stations:        3
         Channel Utilization:       25 (9 %)
    BSSID 2                 : 3c:90:66:55:44:34
         Signal             : 70%
         Radio type         : 802.11ax
         Band               : 6 GHz
         Channel            : 37

SSID 3 :
    Network type            : Infrastructure
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : 90:03:b7:aa:bb:cc
         Signal             : 40%
         Radio type         : 802.11ac
         Band               : 5 GHz
         Channel            : 149
"""

NETSH_FR = (
    "\r\nNom de l'interface : Wi-Fi\r\nIl existe actuellement 2 réseaux visibles.\r\n\r\n"
    "SSID 1 : ANAFI-G-123456\r\n"
    "    Type de réseau          : Infrastructure\r\n"
    "    Authentification        : Ouvert\r\n"
    "    Chiffrement             : Aucun\r\n"
    "    BSSID 1                 : 90:03:b7:4a:11:22\r\n"
    "         Signal             : 64 %\r\n"
    "         Type de radio      : 802.11ac\r\n"
    "         Bande              : 5 GHz\r\n"
    "         Canal              : 157\r\n"
    "         Taux de base (Mbits/s) : 6 12 24\r\n"
    "\r\n"
    "SSID 2 : Freebox-ABCDEF\r\n"
    "    Type de réseau          : Infrastructure\r\n"
    "    Authentification        : WPA2 - Personnel\r\n"
    "    Chiffrement             : CCMP\r\n"
    "    BSSID 1                 : f4:ca:e5:01:02:03\r\n"
    "         Signal             : 100 %\r\n"
    "         Type de radio      : 802.11ax\r\n"
    "         Bande              : 2,4 GHz\r\n"
    "         Canal              : 1\r\n"
)


def test_netsh_english_parses_every_bssid():
    found = parse_netsh(NETSH_EN)
    assert [n.bssid for n in found] == ["60:60:1f:12:34:56", "3c:90:66:55:44:33", "3c:90:66:55:44:34",
                                        "90:03:b7:aa:bb:cc"]
    tello = found[0]
    assert (tello.ssid, tello.signal_percent, tello.channel, tello.band_ghz) == ("TELLO-5A1B2C", 82, 6, 2.4)
    assert tello.rssi_dbm == -59.0
    assert tello.freq_hz == 2437000000
    assert found[2].freq_hz == 6135000000
    assert found[3].ssid is None
    assert found[3].freq_hz == 5745000000


def test_netsh_french_with_crlf_and_non_breaking_space():
    found = parse_netsh(NETSH_FR)
    assert [(n.ssid, n.signal_percent, n.channel, n.band_ghz) for n in found] == [
        ("ANAFI-G-123456", 64, 157, 5.0), ("Freebox-ABCDEF", 100, 1, 2.4)]
    assert found[0].radio == "802.11ac"


def test_netsh_round_sends_only_drone_access_points():
    messages = netsh_round_messages(Agregateur("n-1"), NETSH_EN, 1000)
    assert [m["mac"] for m in messages] == ["60:60:1f:12:34:56", "90:03:b7:aa:bb:cc"]
    assert all(m["source"] == "wifi-ap" and m["signature"] == "wifi" for m in messages)
    assert messages[1]["vendor"] == "Parrot"
    assert messages[1]["freqHz"] == 5745000000


def test_quality_conversion_matches_windows_scale():
    assert quality_to_dbm(0) == -100.0
    assert quality_to_dbm(100) == -50.0
    assert quality_to_dbm(130) == -50.0


def test_console_decoding_handles_utf16_and_oem():
    assert "réseaux" in decode_console(NETSH_FR.encode("utf-16"))
    assert "réseaux" in decode_console(NETSH_FR.encode("cp850"))
    assert "réseaux" in decode_console(NETSH_FR.encode("utf-8"))


def test_split_rounds_and_generated_files_round_trip():
    for language in ("fr", "en"):
        text = render_netsh(EXAMPLE_NETWORKS, language) * 2
        rounds = split_rounds(text)
        assert len(rounds) == 2
        parsed = parse_netsh(rounds[0])
        assert [(n.bssid, n.signal_percent, n.channel, n.band_ghz) for n in parsed] == [
            (n.bssid, n.signal_percent, n.channel, n.band_ghz) for n in EXAMPLE_NETWORKS]


def wlan_buffer(entries: list[tuple[bytes, bytes, int, int, bytes]]) -> bytes:
    size = ctypes.sizeof(WlanBssEntry)
    heads = bytearray()
    tails = bytearray()
    base = 8 + size * len(entries)
    for index, (ssid, bssid, rssi, freq_khz, elements) in enumerate(entries):
        entry = WlanBssEntry()
        entry.ssid.length = len(ssid)
        ctypes.memmove(entry.ssid.ssid, ssid, len(ssid))
        ctypes.memmove(entry.bssid, bssid, 6)
        entry.rssi_dbm = rssi
        entry.center_frequency_khz = freq_khz
        entry.ie_offset = base + len(tails) - (8 + index * size)
        entry.ie_size = len(elements)
        heads += bytes(entry)
        tails += elements
    body = bytes(heads) + bytes(tails)
    return struct.pack("<II", 8 + len(body), len(entries)) + body


def test_wlan_bss_entry_has_windows_size():
    assert ctypes.sizeof(WlanBssEntry) == 360


def test_wlan_bss_list_exposes_information_elements_and_remote_id():
    beacon = bytes.fromhex(VECTORS["wifi_beacon_frame"])
    elements = beacon[36:]
    buffer = wlan_buffer([
        (b"RID-1581F5FJD239C00D", bytes.fromhex("02aabbccddee"), -67, 2437000, elements),
        (b"Livebox", bytes.fromhex("3c9066554433"), -40, 5180000, b"\x00\x07Livebox"),
    ])
    found = parse_bss_list(buffer)
    assert [n.channel for n in found] == [6, 36]
    assert found[0].information_elements == elements
    messages = wlan_bss_messages(Agregateur("n-1"), found[0], 1000)
    kinds = [(m["type"], m.get("transport")) for m in messages]
    assert ("remoteid", "wifi-beacon") in kinds
    assert any(m.get("source") == "wifi-ap" for m in messages)


def test_radiotap_reads_channel_rssi_with_and_without_tsft():
    frame = build_beacon("60:60:1f:12:34:56", b"\x00\x04TEST")
    for with_tsft in (False, True):
        packet = parse_radiotap(build_radiotap(frame, 5745, -61, with_tsft=with_tsft))
        assert (packet.freq_mhz, packet.rssi_dbm, packet.frame) == (5745, -61.0, frame)


def test_radiotap_extended_presence_and_fcs():
    frame = build_data("60:60:1f:12:34:56", "a4:5e:60:01:02:03", b"x" * 10)
    present = (1 << 1) | (1 << 3) | (1 << 5) | (1 << 31)
    second_word = 1 << 5
    header_body = bytes([0x10, 0]) + struct.pack("<HH", 2412, 0xA0) + struct.pack("<b", -48)
    length = 12 + len(header_body)
    packet = struct.pack("<BBHII", 0, 0, length, present, second_word) + header_body + frame + b"FCS!"
    parsed = parse_radiotap(packet)
    assert parsed.frame == frame
    assert parsed.freq_mhz == 2412
    assert parsed.rssi_dbm == -48.0


def test_radiotap_bad_fcs_and_garbage():
    packet = bytearray(build_radiotap(b"\x80" + bytes(40), 2437, -50))
    packet[8] = 0x40
    assert parse_radiotap(bytes(packet)).is_fcs_bad
    with pytest.raises(RadiotapError):
        parse_radiotap(b"\x01\x00\x08\x00")


def test_80211_header_transmitters():
    data = parse_header(build_data("60:60:1f:12:34:56", "a4:5e:60:01:02:03", b""))
    assert (data.kind, data.transmitter, data.bssid) == (2, "60:60:1f:12:34:56", "60:60:1f:12:34:56")
    uplink = parse_header(build_data("a4:5e:60:01:02:03", "60:60:1f:12:34:56", b"", from_ds=False))
    assert uplink.bssid == "60:60:1f:12:34:56"
    rts = parse_header(build_control(11, "a4:5e:60:01:02:03", "60:60:1f:12:34:56"))
    assert rts.transmitter == "60:60:1f:12:34:56"
    ack = parse_header(build_control(13, "60:60:1f:12:34:56", None))
    assert ack.transmitter is None and ack.receiver == "60:60:1f:12:34:56"


def test_dji_droneid_round_trip_and_units():
    element = build_dji_element("08QDE6P0012345", 48.6921, 6.1844, 48.69, 6.18, 120, 85, 7)
    info = find_dji_droneid(element)
    assert info.serial == "08QDE6P0012345"
    assert info.sequence == 7
    assert info.latitude == pytest.approx(48.6921, abs=1e-5)
    assert info.longitude == pytest.approx(6.1844, abs=1e-5)
    raw_lat = struct.unpack_from("<i", element, 2 + 7 + 21 + 4)[0]
    assert raw_lat == pytest.approx(math.radians(48.6921) * 1e7, abs=10)
    assert info.state["motor_on"] and info.state["in_air"]


def test_dji_droneid_rejects_other_vendors_and_subcommands():
    element = bytearray(build_dji_element("X", 1, 1, 1, 1, 0, 0, 0))
    assert decode_dji_vendor_body(bytes(element[2:])) is not None
    element[2 + 6] = 0x11
    assert decode_dji_vendor_body(bytes(element[2:])) is None
    assert decode_dji_vendor_body(bytes.fromhex("fa0bbc0d") + bytes(80)) is None
    assert decode_dji_vendor_body(bytes.fromhex("263712")) is None


def test_monitor_decodes_remote_id_beacon_and_nan_from_radiotap():
    analyser = AnalyseurTrames(Agregateur("n-1"), Pisteur("n-1"))
    beacon = build_radiotap(bytes.fromhex(VECTORS["wifi_beacon_frame"]), 2437, -66)
    nan = build_radiotap(bytes.fromhex(VECTORS["wifi_nan_action_frame"]), 2437, -71)
    messages = analyser.handle_packet(beacon, LINKTYPE_RADIOTAP, 1000)
    messages += analyser.handle_packet(nan, LINKTYPE_RADIOTAP, 2600)
    remote = [m for m in messages if m["type"] == "remoteid"]
    assert [m["transport"] for m in remote] == ["wifi-beacon", "wifi-nan"]
    assert remote[0]["rssiDb"] == -66.0
    assert remote[0]["uasId"] == "1581F5FJD239C00DW22E"


def test_monitor_tracks_frames_of_known_drone_only():
    analyser = AnalyseurTrames(Agregateur("n-1"), Pisteur("n-1"))
    drone, phone, stranger = "90:03:b7:4a:11:22", "a4:5e:60:01:02:03", "3c:90:66:55:44:33"
    assert analyser.handle_packet(build_radiotap(build_data(drone, phone, b""), 5745, -50), LINKTYPE_RADIOTAP, 0)
    assert not analyser.handle_packet(build_radiotap(build_data(stranger, phone, b""), 5745, -40), LINKTYPE_RADIOTAP, 1)
    burst = []
    for t in range(10, 1200, 20):
        burst += analyser.handle_packet(build_radiotap(build_data(drone, phone, b""), 5745, -55), LINKTYPE_RADIOTAP, t)
    frame_detections = [m for m in burst if m.get("source") == "wifi-frame"]
    assert len(frame_detections) == 1
    assert frame_detections[0]["freqHz"] == 5745000000
    assert frame_detections[0]["vendor"] == "Parrot"
    assert analyser.statistiques.drone_frames == 1 + len(range(10, 1200, 20))


def test_pisteur_bins_holds_and_fills_with_noise_floor():
    pisteur = Pisteur("n-1", forced_target="AA:BB:CC:DD:EE:FF")
    assert pisteur.flush(None, 0) == []
    pisteur.observe("aa:bb:cc:dd:ee:ff", 5745000000, -60, 10)
    pisteur.observe("aa:bb:cc:dd:ee:ff", 5745000000, -50, 20)
    pisteur.observe("aa:bb:cc:dd:ee:ff", 5745000000, -70, 250)
    [message] = pisteur.flush(None, 520)
    assert message["samplesDb"] == [-50, -50, -70, -70, -70]
    assert (message["t0"], message["dtMs"], message["freqHz"]) == (0, 100, 5745000000)
    [following] = pisteur.flush(None, 1100)
    assert following["t0"] == 500
    assert following["samplesDb"] == [-70, -97.0, -97.0, -97.0, -97.0, -97.0]


def test_pisteur_picks_strongest_drone_in_task_band():
    pisteur = Pisteur("n-1")
    pisteur.observe("60:60:1f:00:00:01", 2437000000, -40, 100)
    pisteur.observe("90:03:b7:00:00:02", 5745000000, -70, 100)
    pisteur.observe("90:03:b7:00:00:03", 5785000000, -60, 100)
    assert pisteur.target(AmplitudeRequest(5800000000, 20000000), 200) == "90:03:b7:00:00:03"
    assert pisteur.target(AmplitudeRequest(2440000000, 20000000), 200) == "60:60:1f:00:00:01"
    assert pisteur.flush(None, 0) == []
    pisteur.flush(AmplitudeRequest(5800000000, 20000000), 0)
    [message] = pisteur.flush(AmplitudeRequest(5800000000, 20000000), 600)
    assert message["freqHz"] == 5800000000
    assert message["mac"] == "90:03:b7:00:00:03"


def test_channel_hopping_visits_social_channel_and_locks():
    cycle = build_cycle((1, 11), (149, 36))
    channels = [hop.channel for hop in cycle]
    assert channels == [6, 1, 11, 6, 149, 36]
    plan = PlanDeSauts(cycle)
    assert [plan.next_hop().channel for _ in range(7)] == [6, 1, 11, 6, 149, 36, 6]
    plan.lock(149)
    locked = [plan.next_hop().channel for _ in range(2 * LOCKED_SOCIAL_EVERY)]
    assert locked.count(SOCIAL_CHANNEL) == 2
    assert set(locked) == {149, SOCIAL_CHANNEL}
    plan.lock(None)
    assert plan.next_hop().channel in channels
    assert parse_channels("149; 153,157") == (149, 153, 157)


def test_pcap_round_trip_and_big_endian():
    stream = io.BytesIO()
    writer = PcapWriter(stream)
    writer.write(1000.5, b"abc")
    writer.write(2000.0, b"defg")
    stream.seek(0)
    packets = list(read_packets(stream))
    assert [(p.t_ms, p.linktype, p.data) for p in packets] == [(1000.5, 127, b"abc"), (2000.0, 127, b"defg")]
    big = struct.pack(">IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 127) + struct.pack(">IIII", 1, 2000, 2, 2) + b"xy"
    [packet] = list(read_packets(io.BytesIO(big)))
    assert (packet.t_ms, packet.data) == (1002.0, b"xy")


def pcapng_block(block_type: int, body: bytes) -> bytes:
    padded = body + bytes((-len(body)) % 4)
    length = len(padded) + 12
    return struct.pack("<II", block_type, length) + padded + struct.pack("<I", length)


def test_pcapng_reader():
    section = pcapng_block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    interface = pcapng_block(1, struct.pack("<HHI", 127, 0, 65535) + struct.pack("<HHB3x", 9, 1, 9) + bytes(4))
    timestamp_ns = 1_500_000_000
    packet = pcapng_block(6, struct.pack("<IIIII", 0, timestamp_ns >> 32, timestamp_ns & 0xFFFFFFFF, 3, 3) + b"abc")
    [read] = list(read_packets(io.BytesIO(section + interface + packet)))
    assert (read.linktype, read.data) == (127, b"abc")
    assert read.t_ms == pytest.approx(1500.0)


def test_replayed_example_gives_bearing_feed_peaking_at_drone_azimuth():
    agregateur = Agregateur("n-1")
    analyser = AnalyseurTrames(agregateur, Pisteur("n-1", forced_target=ANAFI_MAC))
    amplitudes, others = [], []
    for frame in build_frames():
        t = int(frame.t_ms - START_MS)
        others += analyser.handle_packet(frame.packet, LINKTYPE_RADIOTAP, t)
        amplitudes += analyser.pisteur.flush(None, t)
    samples = [(a["t0"] + i * a["dtMs"], db) for a in amplitudes for i, db in enumerate(a["samplesDb"])]
    smoothed = [(samples[i][0], sum(db for _, db in samples[i - 5:i + 5]) / 10) for i in range(5, len(samples) - 5)]
    best_t, _ = max(smoothed, key=lambda sample: sample[1])
    azimuth = 360.0 * (best_t / 1000) / DURATION_S
    assert abs(azimuth - ANAFI_AZIMUTH_DEG) < 25
    assert len(samples) >= 180
    transports = {m.get("transport") for m in others if m["type"] == "remoteid"}
    assert transports == {"wifi-beacon", "wifi-nan", "dji-wifi"}
    access_points = {m["mac"] for m in others if m.get("source") == "wifi-ap"}
    assert "3c:90:66:55:44:33" not in access_points
    assert ANAFI_MAC in access_points


def test_hello_announces_pc_wifi_class_and_radios():
    args = parser().parse_args(["windows"])
    assert radios_of(args) == ["wifi", "ble"]
    assert radios_of(parser().parse_args(["moniteur"])) == ["wifi", "wifi-monitor"]
    assert radios_of(parser().parse_args(["windows", "--sans-ble"])) == ["wifi"]
    message = protocole.hello("n-1", "PC", ["wifi", "wifi-monitor"], None,
                              antenna=protocole.directive_antenna(9, 60, 18))
    assert message["agentClass"] == "pc-wifi"
    assert message["caps"]["radios"] == ["wifi", "wifi-monitor"]
    assert message["caps"]["calDbm"] == 0
    assert message["caps"]["antenna"]["kind"] == "directive"


def test_oui_table_and_channels():
    assert vendor_of_mac("E4-7A-2C-00-00-01") == "DJI"
    assert vendor_of_mac("ec:5b:cd:e1:00:00") == "Autel"
    assert vendor_of_mac("ec:5b:cd:01:00:00") is None
    assert classify_access_point("", "38:1d:14:00:00:01").vendor == "Skydio"
    assert classify_access_point("Mavic-Air-ab12cd", None).vendor == "DJI"
    assert hz_to_channel(channel_to_hz(149)) == 149
    assert hz_to_channel(channel_to_hz(37, 6.0)) == 37
    assert hz_to_channel(2484000000) == 14
