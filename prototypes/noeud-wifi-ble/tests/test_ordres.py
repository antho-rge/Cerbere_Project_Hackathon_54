import shlex

import pytest

from noeud import protocole
from noeud.agregateur import Agregateur
from noeud.annuaire import Annuaire, Observation
from noeud.cli import orders_of, parser, radios_of
from noeud.exemples import ANAFI_CHANNEL, ANAFI_MAC, DJI_CHANNEL, RID_MAC, START_MS, TELLO_CHANNEL, build_frames
from noeud.moniteur import AnalyseurTrames
from noeud.ordres import Contexte, Executant
from noeud.pc import netsh_round_messages
from noeud.pcap import LINKTYPE_RADIOTAP
from noeud.pisteur import AmplitudeRequest, Pisteur
from noeud.sauts import PlanDeSauts, channels_between
from noeud.sortie import AmplitudeTask, SortieWebSocket

ALL_ORDERS = ("lockChannel", "watchBand", "followMac", "identify")
TICK_MS = 250
NETSH_ROUND = """
SSID 1 : ANAFI-G-123456
    BSSID 1                 : 90:03:b7:4a:11:22
         Signal             : 64 %
         Bande              : 5 GHz
         Canal              : 149
SSID 2 : Livebox-1234
    BSSID 1                 : 3c:90:66:55:44:33
         Signal             : 90 %
         Bande              : 2,4 GHz
         Canal              : 11
"""


def monitor_rig(orders=ALL_ORDERS, radio=True):
    agregateur = Agregateur("n-1")
    analyser = AnalyseurTrames(agregateur, Pisteur("n-1"))
    contexte = Contexte("n-1", agregateur, radio=PlanDeSauts() if radio else None, pisteur=analyser.pisteur)
    executant = Executant(contexte, orders)
    analyser.observers.append(executant.observe)
    return executant, analyser


def order(order_id, kind, **params):
    return {"type": "order", "orderId": order_id, "order": kind, "params": params, "issuedBy": "n-ui", "t": 0}


def replay(executant, analyser, until_ms=None):
    statuses, amplitudes = [], []
    next_tick = 0
    for frame in build_frames():
        t = int(frame.t_ms - START_MS)
        if until_ms is not None and t > until_ms:
            break
        analyser.handle_packet(frame.packet, LINKTYPE_RADIOTAP, t)
        amplitudes += analyser.pisteur.flush(None, t)
        if t >= next_tick:
            statuses += executant.tick(t)
            next_tick = t + TICK_MS
    return statuses, amplitudes


def by_status(messages, status):
    return [message for message in messages if message["status"] == status]


def test_lock_channel_full_cycle_holds_radio_then_releases_it():
    executant, analyser = monitor_rig()
    plan = executant.contexte.radio
    first = executant.receive(order("o-1", "lockChannel", freqHz=5_745_000_000, durationMs=5000), 0)
    assert [message["status"] for message in first] == ["accepted", "running"]
    assert all(message["type"] == "orderStatus" and message["nodeId"] == "n-1" for message in first)
    assert {plan.next_hop().channel for _ in range(20)} == {ANAFI_CHANNEL}
    statuses, _ = replay(executant, analyser, until_ms=6000)
    running = by_status(statuses, "running")
    assert len(running) >= 3
    assert all(0 < message["progress"] < 1 for message in running)
    [done] = by_status(statuses, "done")
    assert done["progress"] == 1.0
    assert done["result"]["canal"] == ANAFI_CHANNEL
    assert done["result"]["trames"] > 100
    assert done["result"]["niveauMaxDbm"] < 0
    assert plan.override is None
    assert executant.running == {}


def test_order_ends_exactly_at_duration_and_sends_nothing_after():
    executant, _ = monitor_rig()
    executant.receive(order("o-1", "lockChannel", freqHz=2_437_000_000, durationMs=1000), 0)
    assert by_status(executant.tick(999), "done") == []
    assert by_status(executant.tick(1000), "done")[0]["orderId"] == "o-1"
    assert executant.tick(5000) == []


def test_follow_mac_counts_frames_gives_median_and_restores_target():
    executant, analyser = monitor_rig()
    executant.receive(order("o-2", "followMac", mac=ANAFI_MAC.upper(), durationMs=8000), 0)
    assert analyser.pisteur.forced_target == ANAFI_MAC
    statuses, amplitudes = replay(executant, analyser, until_ms=9000)
    [done] = by_status(statuses, "done")
    assert done["result"]["mac"] == ANAFI_MAC
    assert done["result"]["trames"] > 100
    assert -97 < done["result"]["niveauMedianDbm"] <= done["result"]["niveauMaxDbm"]
    assert done["result"]["canaux"] == str(ANAFI_CHANNEL)
    assert amplitudes and {message["mac"] for message in amplitudes} == {ANAFI_MAC}
    assert analyser.pisteur.forced_target is None


def test_follow_mac_of_non_drone_address_feeds_the_tracker():
    executant, analyser = monitor_rig()
    home = "3c:90:66:55:44:33"
    executant.receive(order("o-3", "followMac", mac=home, durationMs=20000), 0)
    replay(executant, analyser, until_ms=3000)
    assert home in analyser.pisteur.histories


def test_watch_band_reports_busy_channels_of_the_band_only():
    executant, analyser = monitor_rig()
    executant.receive(order("o-4", "watchBand", lowHz=5_725_000_000, highHz=5_875_000_000, durationMs=10000), 0)
    assert set(executant.contexte.radio.override) == {149, 153, 157, 161, 165}
    statuses, _ = replay(executant, analyser, until_ms=11000)
    [done] = by_status(statuses, "done")
    occupied = done["result"]["canauxOccupes"].split(",")
    assert occupied == [str(ANAFI_CHANNEL), str(DJI_CHANNEL)]
    assert str(TELLO_CHANNEL) not in done["result"]["canauxParcourus"].split(",")
    assert f"{ANAFI_CHANNEL}:" in done["result"]["niveauxDbm"]
    assert executant.contexte.radio.override is None


def test_identify_reports_oui_ssid_frame_types_and_remote_id():
    executant, analyser = monitor_rig()
    replay(executant, analyser, until_ms=20000)
    anafi = executant.receive(order("o-5", "identify", mac=ANAFI_MAC), 20000)
    assert [message["status"] for message in anafi] == ["accepted", "running", "done"]
    result = anafi[-1]["result"]
    assert result["connue"] is True
    assert result["oui"] == "Parrot"
    assert result["ssid"].startswith("ANAFI")
    assert "donnees" in result["types"] and "balise" in result["types"]
    assert result["adresseAleatoire"] is False
    assert all(value is None or isinstance(value, (str, int, float, bool)) for value in result.values())
    rid = executant.receive(order("o-6", "identify", mac=RID_MAC), 20000)[-1]["result"]
    assert rid["uasId"] == "1581F5FJD239C00DW22E"
    assert rid["positionAnnoncee"] is True
    unknown = executant.receive(order("o-7", "identify", mac="02:00:00:00:00:01"), 20000)[-1]["result"]
    assert unknown["connue"] is False
    assert unknown["adresseAleatoire"] is True


def test_identify_resolves_track_id_from_a_task_with_mac():
    executant, _ = monitor_rig()
    executant.remember_task({"type": "task", "mode": "amplitude", "trackId": "m-2", "mac": ANAFI_MAC.upper()})
    [*_, done] = executant.receive(order("o-8", "identify", trackId="m-2"), 0)
    assert done["status"] == "done"
    assert done["result"]["mac"] == ANAFI_MAC


@pytest.mark.parametrize("message, reason_part", [
    (order("r-1", "captureIq", centerHz=5_785_000_000), "non pris en charge"),
    (order("r-2", "followMac", mac="pas-une-mac"), "mal formé"),
    (order("r-3", "identify", trackId="m-99"), "inconnue du nœud"),
    (order("r-4", "lockChannel", freqHz=868_000_000), "aucun canal"),
    (order("r-5", "lockChannel", freqHz=2_437_000_000, durationMs=3_600_000), "durationMs"),
    (order("r-6", "watchBand", lowHz=5_900_000_000, highHz=5_800_000_000), "lowHz < highHz"),
])
def test_refusals_carry_a_reason(message, reason_part):
    executant, _ = monitor_rig()
    [refused] = executant.receive(message, 0)
    assert refused["status"] == "refused"
    assert reason_part in refused["reason"]
    assert executant.running == {}


def test_two_radio_orders_conflict_but_follow_and_lock_coexist():
    executant, _ = monitor_rig()
    executant.receive(order("o-1", "lockChannel", freqHz=2_437_000_000), 0)
    [refused] = executant.receive(order("o-2", "watchBand", lowHz=2_400_000_000, highHz=2_500_000_000), 0)
    assert refused["status"] == "refused" and "o-1" in refused["reason"]
    assert by_status(executant.receive(order("o-3", "followMac", mac=ANAFI_MAC), 0), "accepted")


def test_lock_channel_without_radio_is_refused():
    executant, _ = monitor_rig(radio=False)
    [refused] = executant.receive(order("o-1", "lockChannel", freqHz=2_437_000_000), 0)
    assert refused["status"] == "refused"


def test_refused_channel_fails_the_order_and_releases_the_radio():
    executant, _ = monitor_rig()
    executant.receive(order("o-1", "lockChannel", freqHz=5_825_000_000), 0)
    executant.contexte.radio.refused.add(165)
    [failed] = executant.tick(100)
    assert failed["status"] == "failed" and "165" in failed["reason"]
    assert executant.contexte.radio.override is None


def test_duplicate_order_is_ignored_and_stop_all_fails_running_orders():
    executant, _ = monitor_rig()
    assert executant.receive(order("o-1", "followMac", mac=ANAFI_MAC), 0)
    assert executant.receive(order("o-1", "followMac", mac=ANAFI_MAC), 10) == []
    [failed] = executant.stop_all()
    assert failed["status"] == "failed" and failed["reason"] == "nœud arrêté"


def test_windows_netsh_rounds_feed_watch_band_and_follow_mac():
    agregateur = Agregateur("n-1")
    executant = Executant(Contexte("n-1", agregateur), orders_of(parser().parse_args(["windows"])))
    executant.receive(order("o-1", "watchBand", lowHz=5_150_000_000, highHz=5_875_000_000, durationMs=10000), 0)
    executant.receive(order("o-2", "followMac", mac=ANAFI_MAC, durationMs=10000), 0)
    for t in (0, 6000):
        netsh_round_messages(agregateur, NETSH_ROUND, t, executant.observe)
    done = {message["orderId"]: message["result"] for message in executant.tick(10000)}
    assert done["o-1"]["canauxOccupes"] == "149"
    assert done["o-2"]["trames"] == 2
    assert done["o-2"]["niveauMedianDbm"] == -68.0


def test_modes_announce_what_they_can_do():
    assert orders_of(parser().parse_args(["moniteur"])) == ALL_ORDERS
    assert orders_of(parser().parse_args(["moniteur", "--canal-fixe", "6"])) == ("followMac", "identify")
    assert orders_of(parser().parse_args(["windows"])) == ("watchBand", "followMac", "identify")
    assert orders_of(parser().parse_args(["rejeu-pcap", "x.pcap"])) == ALL_ORDERS
    assert orders_of(parser().parse_args(["ble"])) == ("identify",)
    assert radios_of(parser().parse_args(["moniteur", "--avec-ble"])) == ["wifi", "wifi-monitor", "ble"]
    hello = protocole.hello("n-1", "PC", ["wifi"], None, orders=["identify"], token="secret")
    assert hello["caps"]["orders"] == ["identify"]
    assert hello["token"] == "secret"
    assert "token" not in protocole.hello("n-1", "PC", ["wifi"], None)


def test_task_mac_overrides_the_strongest_drone():
    pisteur = Pisteur("n-1")
    pisteur.observe(ANAFI_MAC, 5_745_000_000, -40.0, 0)
    pisteur.observe(RID_MAC, 5_745_000_000, -80.0, 0)
    assert pisteur.target(AmplitudeRequest(5_745_000_000, 20_000_000), 100) == ANAFI_MAC
    assert pisteur.target(AmplitudeRequest(5_745_000_000, 20_000_000, RID_MAC.upper()), 100) == RID_MAC
    assert pisteur.is_followed(RID_MAC)
    assert pisteur.target(AmplitudeRequest(5_745_000_000, 20_000_000), 100) == ANAFI_MAC
    assert not pisteur.is_followed(RID_MAC)


def test_task_mac_reaches_the_amplitude_task_and_the_flux():
    output = SortieWebSocket("ws://inutilise")
    output.accept_task({"type": "task", "taskId": "t-1", "mode": "amplitude", "centerHz": 2_437_000_000,
                        "spanHz": 20_000_000, "durationMs": 5000, "trackId": "m-1", "mac": "60:60:1F:12:34:56"})
    task = output.active_amplitude_task()
    assert task.mac == "60:60:1f:12:34:56"
    assert task.matches({"freqHz": 5_745_000_000, "mac": "60:60:1f:12:34:56"}, 0)
    assert not task.matches({"freqHz": 2_437_000_000, "mac": "aa:aa:aa:aa:aa:aa"}, 0)
    assert AmplitudeTask(2_437_000_000, 20_000_000, 10).matches({"freqHz": 2_437_000_000}, 0)


def test_task_mac_drives_monitor_amplitude_flux_without_cible():
    _, analyser = monitor_rig()
    request = AmplitudeRequest(5_745_000_000, 20_000_000, ANAFI_MAC)
    amplitudes = []
    for frame in build_frames():
        t = int(frame.t_ms - START_MS)
        if t > 3000:
            break
        analyser.handle_packet(frame.packet, LINKTYPE_RADIOTAP, t)
        amplitudes += analyser.pisteur.flush(request, t)
    assert amplitudes and {message["mac"] for message in amplitudes} == {ANAFI_MAC}


def test_websocket_output_answers_orders_and_tasks():
    output = SortieWebSocket("ws://inutilise")
    output.hello = {"nodeId": "n-1"}
    output.accept_order(order("o-1", "identify", mac=ANAFI_MAC))
    assert output.queue.get_nowait()["status"] == "refused"
    executant, _ = monitor_rig()
    output.order_handler = lambda message: executant.receive(message, 0)
    output.task_handler = executant.remember_task
    output.accept_order(order("o-2", "identify", mac=ANAFI_MAC))
    assert [output.queue.get_nowait()["status"] for _ in range(3)] == ["accepted", "running", "done"]
    output.accept_task({"type": "task", "mode": "scan", "trackId": "m-4", "mac": ANAFI_MAC})
    assert executant.contexte.track_macs["m-4"] == ANAFI_MAC


def test_command_generated_by_the_map_is_accepted(monkeypatch):
    monkeypatch.delenv("NOEUD_JETON", raising=False)
    generated = 'uv run noeud-rid --serveur ws://10.0.0.2:8780/ws --node-id sdr-0a1b --nom "Alpha SDR" --apparie p-77aa ble'
    args = parser().parse_args(shlex.split(generated)[3:])
    assert (args.node_id, args.apparie, args.nom, args.mode, args.jeton) == ("sdr-0a1b", "p-77aa", "Alpha SDR", "ble", None)
    with_token = parser().parse_args(["--node-id", "n-pi", "--apparie", "p-1", "--jeton", "abc", "moniteur",
                                      "--interface", "wlan1"])
    assert (with_token.node_id, with_token.apparie, with_token.jeton, with_token.interface) == ("n-pi", "p-1", "abc", "wlan1")
    monkeypatch.setenv("NOEUD_JETON", "depuis-env")
    assert parser().parse_args(["windows"]).jeton == "depuis-env"


def test_channels_between_and_directory_eviction():
    assert channels_between(2_400_000_000, 2_500_000_000) == tuple(range(1, 14))
    assert channels_between(5_725_000_000, 5_875_000_000) == (149, 153, 157, 161, 165)
    annuaire = Annuaire(capacity=10)
    for index in range(30):
        annuaire.record(Observation(f"02:00:00:00:00:{index:02x}", 6, 2_437_000_000, -50.0, index, "balise"))
    assert len(annuaire.fiches) <= 10
    assert annuaire.get("02:00:00:00:00:1d") is not None
    assert annuaire.get("02:00:00:00:00:00") is None
