import asyncio
import io
import json
from pathlib import Path

import pytest

from noeud import protocole
from noeud.agregateur import Agregateur
from noeud.drones_wifi import channel_to_hz, classify_access_point
from noeud.lignes import handle_line
from noeud.simulation import distance_m, scenario
from noeud.sortie import SortieConsole, SortieWebSocket
from remoteid.transports import Transport, build_ble_service_data

VECTORS = json.loads((Path(__file__).parent.parent / "vecteurs" / "vectors.json").read_text())
PROTOCOL_SIGNATURES = {"elrs", "crossfire", "dji", "wifi", "analog-video", "unknown"}
PROTOCOL_KINDS = {"phone", "sdr", "central", "sim", "ui"}
DETECTION_FIELDS = {"nodeId": str, "t": int, "freqHz": int, "bwHz": int, "rssiDb": float, "snrDb": float,
                    "signature": str, "confidence": float}


def assert_valid_detection(message):
    assert message["type"] == "detection"
    for name, kind in DETECTION_FIELDS.items():
        assert isinstance(message[name], (int, float) if kind is float else kind), name
    assert message["signature"] in PROTOCOL_SIGNATURES


def ble_line(hex_message, counter=1, mac="aa:bb:cc:dd:ee:ff", rssi=-60):
    payload = build_ble_service_data(counter, bytes.fromhex(hex_message)).hex()
    return json.dumps({"src": "ble", "mac": mac, "rssi": rssi, "hex": payload})


def test_hello_uses_existing_kind():
    message = protocole.hello("n-1", "RID", ["ble"], "n-phone")
    assert message["kind"] in PROTOCOL_KINDS
    assert message["pairedWith"] == "n-phone"
    assert message["caps"]["iq"] is False


def test_ble_lines_build_detection_then_remoteid_with_pilot():
    agregateur = Agregateur("n-1")
    outgoing = []
    for t, name in enumerate(["basic_id", "system", "operator_id", "location"]):
        outgoing += handle_line(agregateur, ble_line(VECTORS[name]), 1000 + t)
    detection = outgoing[0]
    assert_valid_detection(detection)
    assert detection["transport"] == "ble4"
    remote = [m for m in outgoing if m["type"] == "remoteid"][-1]
    assert remote["uasId"] == "1581F5FJD239C00DW22E"
    assert remote["drone"]["lat"] == pytest.approx(48.6921, abs=1e-7)
    assert remote["pilot"] == {"lat": pytest.approx(48.691, abs=1e-7), "lon": pytest.approx(6.183, abs=1e-7),
                               "altGeoM": 230.5, "source": "live"}
    assert remote["operatorId"] == "FRAabcdefgh12345"
    assert remote["eu"] == {"category": 1, "class": 2}


def test_wifi_beacon_line():
    agregateur = Agregateur("n-1")
    line = json.dumps({"src": "wifi", "mac": "02:11:22:33:44:55", "rssi": -70, "ch": 6,
                       "hex": VECTORS["wifi_beacon_frame"]})
    detection, remote = handle_line(agregateur, line, 5000)
    assert_valid_detection(detection)
    assert detection["signature"] == "wifi"
    assert detection["freqHz"] == 2437000000
    assert remote["transport"] == "wifi-beacon"
    assert remote["pilot"]["source"] == "live"


def test_nan_line():
    line = json.dumps({"src": "wifi", "rssi": -70, "ch": 6, "hex": VECTORS["wifi_nan_action_frame"]})
    outgoing = handle_line(Agregateur("n-1"), line, 5000)
    assert outgoing[1]["transport"] == "wifi-nan"


def test_detections_are_rate_limited():
    agregateur = Agregateur("n-1")
    first = handle_line(agregateur, ble_line(VECTORS["location"]), 0)
    second = handle_line(agregateur, ble_line(VECTORS["location"]), 100)
    third = handle_line(agregateur, ble_line(VECTORS["location"]), 1200)
    assert [m["type"] for m in first] == ["detection", "remoteid"]
    assert second == []
    assert [m["type"] for m in third] == ["detection", "remoteid"]


def test_garbage_lines_are_ignored():
    agregateur = Agregateur("n-1")
    assert handle_line(agregateur, "boot: ets Jun  8 2016", 0) == []
    assert handle_line(agregateur, json.dumps({"src": "ble", "hex": "zz"}), 0) == []
    assert handle_line(agregateur, json.dumps({"src": "ble", "hex": "0c00"}), 0) == []


def test_access_point_classification():
    assert classify_access_point("TELLO-5A1B2C", "60:60:1f:12:34:56").model == "Tello"
    assert classify_access_point("ANAFI-123456", None).vendor == "Parrot"
    assert classify_access_point("Livebox-1234", "00:11:22:33:44:55") is None
    assert classify_access_point("", "90:03:b7:00:00:01").vendor == "Parrot"


def test_access_point_line():
    line = json.dumps({"src": "ap", "mac": "60:60:1f:12:34:56", "ssid": "TELLO-5A1B2C", "rssi": -55, "ch": 1})
    (detection,) = handle_line(Agregateur("n-1"), line, 0)
    assert_valid_detection(detection)
    assert detection["freqHz"] == 2412000000
    assert detection["source"] == "wifi-ap"


def test_channel_frequencies():
    assert channel_to_hz(6) == 2437000000
    assert channel_to_hz(14) == 2484000000
    assert channel_to_hz(149) == 5745000000


def test_spoofed_drone_announces_position_far_from_truth():
    drones, _ = scenario(48.6921, 6.1844, spoof=True)
    fake = drones[-1]
    true_lat, true_lon, _ = fake.true_position(10)
    announced = fake.messages(10, 1765500000)[1]
    assert distance_m(true_lat, true_lon, announced.latitude, announced.longitude) == pytest.approx(848, abs=5)


def test_simulated_frames_cover_ble_and_wifi():
    drones, _ = scenario(48.6921, 6.1844, spoof=False)
    transports = {frame.transport for drone in drones for frame in drone.frames(1.0, 1765500000, 1)}
    assert transports == {Transport.BLE_LEGACY, Transport.WIFI_BEACON}


def test_console_output_writes_json_lines():
    stream = io.StringIO()
    output = SortieConsole(stream)
    asyncio.run(output.send({"type": "detection", "nodeId": "n"}))
    assert json.loads(stream.getvalue())["nodeId"] == "n"


def test_websocket_output_sends_hello_ping_and_messages():
    import websockets

    received = []

    async def handler(socket):
        async for raw in socket:
            message = json.loads(raw)
            received.append(message)
            if message["type"] == "ping":
                await socket.send(json.dumps({"type": "pong", "t0": message["t0"], "t1": message["t0"] + 40,
                                              "t2": message["t0"] + 41}))

    async def scenario_run():
        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            output = SortieWebSocket(f"ws://127.0.0.1:{port}/ws")
            await output.start(protocole.hello("n-1", "RID", ["ble"], None))
            await output.send({"type": "detection", "nodeId": "n-1"})
            for _ in range(50):
                if len(received) >= 3:
                    break
                await asyncio.sleep(0.05)
            await output.close()
            return output.offset_ms

    offset = asyncio.run(scenario_run())
    assert [m["type"] for m in received] == ["hello", "ping", "detection"]
    assert 30 <= offset <= 45


def test_amplitude_task_turns_matching_detections_into_amplitude():
    output = SortieWebSocket("ws://inutilise")
    output.accept_task({"type": "task", "mode": "amplitude", "centerHz": 2440000000, "spanHz": 0, "durationMs": 5000})
    detection = {"type": "detection", "nodeId": "n-1", "t": output.clock(), "freqHz": 2440000000,
                 "bwHz": 80000000, "rssiDb": -63.0}
    other = dict(detection, freqHz=5745000000, bwHz=20000000)
    asyncio.run(output.send(detection))
    asyncio.run(output.send(other))
    sent = [output.queue.get_nowait() for _ in range(output.queue.qsize())]
    assert [m["type"] for m in sent] == ["detection", "amplitude", "detection"]
    assert sent[1]["samplesDb"] == [-63.0]


def test_beacon_lines_announce_shifted_position():
    from noeud.balise import beacon_lines, test_drone
    from remoteid.astm import decode_single

    lines = beacon_lines(test_drone(48.6921, 6.1844, 600, 0, 0), 0, 1765500000)
    assert lines[-1] == "commit"
    assert all(len(line) == 50 for line in lines[:-1])
    location = decode_single(bytes.fromhex(lines[1]))
    assert distance_m(48.6921, 6.1844, location.latitude, location.longitude) == pytest.approx(600, abs=1)
