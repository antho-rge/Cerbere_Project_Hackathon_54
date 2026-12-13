from __future__ import annotations

from remoteid.astm import IdType, Location, OperatorLocationType, RemoteIdRecord
from remoteid.transports import Transport

NOISE_FLOOR_DBM = -97.0
BLE_ADVERTISING_CENTER_HZ = 2440000000
BLE_ADVERTISING_SPAN_HZ = 80000000
WIFI_CHANNEL_WIDTH_HZ = 20000000
DJI_WIFI_TRANSPORT = "dji-wifi"
PILOT_SOURCES = {
    OperatorLocationType.TAKEOFF: "takeoff",
    OperatorLocationType.LIVE_GNSS: "live",
    OperatorLocationType.FIXED: "fixed",
}
ID_TYPES = {
    IdType.NONE: "none",
    IdType.SERIAL_NUMBER: "serial",
    IdType.CAA_REGISTRATION: "caa",
    IdType.UTM_UUID: "utm",
    IdType.SPECIFIC_SESSION: "session",
}


AGENT_CLASS_PC_WIFI = "pc-wifi"
WIFI_FRAME_CONFIDENCE = 0.9


def hello(node_id: str, name: str, radios: list[str], paired_with: str | None,
          agent_class: str = AGENT_CLASS_PC_WIFI, antenna: dict | None = None, orders: list[str] | None = None,
          token: str | None = None) -> dict:
    message = {
        "type": "hello",
        "nodeId": node_id,
        "name": name,
        "kind": "sdr",
        "agentClass": agent_class,
        "caps": {
            "sdr": "none",
            "radios": radios,
            "fMinHz": 2400000000,
            "fMaxHz": 5900000000,
            "maxRateHz": 20000000,
            "iq": False,
            "calDbm": 0,
            "remoteId": True,
            "orders": orders or [],
        },
    }
    if token:
        message["token"] = token
    if paired_with:
        message["pairedWith"] = paired_with
    if antenna:
        message["caps"]["antenna"] = antenna
    return message


def pose(node_id: str, t: int, lat: float, lon: float, alt_m: float | None) -> dict:
    return {"type": "pose", "nodeId": node_id, "t": t, "lat": lat, "lon": lon, "altM": alt_m, "accM": 5.0}


def snr(rssi_dbm: float) -> float:
    return round(rssi_dbm - NOISE_FLOOR_DBM, 1)


def frequency_of(transport: Transport, channel: int | None, channel_hz) -> tuple[int, int]:
    if transport in (Transport.BLE_LEGACY, Transport.BLE_LONG_RANGE):
        return BLE_ADVERTISING_CENTER_HZ, BLE_ADVERTISING_SPAN_HZ
    return channel_hz(channel), WIFI_CHANNEL_WIDTH_HZ


def remoteid_detection(node_id: str, t: int, transport: Transport, rssi_dbm: float, freq_hz: int, bw_hz: int,
                       mac: str | None, uas_id: str | None) -> dict:
    is_wifi = transport in (Transport.WIFI_BEACON, Transport.WIFI_NAN)
    return {
        "type": "detection",
        "nodeId": node_id,
        "t": t,
        "freqHz": freq_hz,
        "bwHz": bw_hz,
        "rssiDb": rssi_dbm,
        "snrDb": snr(rssi_dbm),
        "signature": "wifi" if is_wifi else "unknown",
        "confidence": 0.99,
        "source": "remoteid",
        "transport": str(transport),
        "mac": mac,
        "uasId": uas_id,
    }


def directive_antenna(gain_dbi: float, beamwidth_deg: float, front_back_db: float) -> dict:
    return {"kind": "directive", "gainDbi": gain_dbi, "beamwidthDeg": beamwidth_deg, "frontBackDb": front_back_db}


def wifi_frame_detection(node_id: str, t: int, rssi_dbm: float, freq_hz: int, mac: str, match, frame_count: int) -> dict:
    return {
        "type": "detection",
        "nodeId": node_id,
        "t": t,
        "freqHz": freq_hz,
        "bwHz": WIFI_CHANNEL_WIDTH_HZ,
        "rssiDb": rssi_dbm,
        "snrDb": snr(rssi_dbm),
        "signature": match.signature,
        "confidence": WIFI_FRAME_CONFIDENCE,
        "source": "wifi-frame",
        "mac": mac,
        "ssid": None,
        "vendor": match.vendor,
        "model": match.model,
        "reason": f"{frame_count} trames émises par {mac} en 1 s",
    }


def dji_droneid_detection(node_id: str, t: int, rssi_dbm: float, freq_hz: int, mac: str, serial: str) -> dict:
    return {
        "type": "detection",
        "nodeId": node_id,
        "t": t,
        "freqHz": freq_hz,
        "bwHz": WIFI_CHANNEL_WIDTH_HZ,
        "rssiDb": rssi_dbm,
        "snrDb": snr(rssi_dbm),
        "signature": "wifi",
        "confidence": 0.95,
        "source": "remoteid",
        "transport": DJI_WIFI_TRANSPORT,
        "mac": mac,
        "uasId": serial or None,
        "vendor": "DJI",
        "model": "DroneID Wi-Fi",
    }


def dji_droneid_remoteid(node_id: str, t: int, rssi_dbm: float, mac: str, info) -> dict:
    drone = None
    if info.latitude is not None and info.longitude is not None:
        drone = {"lat": info.latitude, "lon": info.longitude, "heightRef": "takeoff",
                 "djiAltitudeRaw": info.altitude_raw, "djiHeightRaw": info.height_raw,
                 "status": 2 if info.state.get("in_air") else 1}
    pilot = None
    if info.home_latitude is not None and info.home_longitude is not None:
        pilot = {"lat": info.home_latitude, "lon": info.home_longitude, "source": "takeoff"}
    return {
        "type": "remoteid",
        "nodeId": node_id,
        "t": t,
        "transport": DJI_WIFI_TRANSPORT,
        "mac": mac,
        "rssiDb": rssi_dbm,
        "uasId": info.serial or None,
        "idType": "serial",
        "uaType": 2,
        "drone": drone,
        "pilot": pilot,
        "operatorId": None,
        "selfId": None,
        "eu": None,
        "djiProductType": info.product_type,
    }


def access_point_detection(node_id: str, t: int, rssi_dbm: float, freq_hz: int, bssid: str, ssid: str | None,
                           match) -> dict:
    return {
        "type": "detection",
        "nodeId": node_id,
        "t": t,
        "freqHz": freq_hz,
        "bwHz": WIFI_CHANNEL_WIDTH_HZ,
        "rssiDb": rssi_dbm,
        "snrDb": snr(rssi_dbm),
        "signature": match.signature,
        "confidence": match.confidence,
        "source": "wifi-ap",
        "mac": bssid,
        "ssid": ssid,
        "vendor": match.vendor,
        "model": match.model,
        "reason": match.reason,
    }


def drone_position(location: Location) -> dict:
    return {
        "lat": location.latitude,
        "lon": location.longitude,
        "altGeoM": location.altitude_geo_m,
        "altBaroM": location.altitude_baro_m,
        "heightM": location.height_m,
        "heightRef": "ground" if location.height_over_ground else "takeoff",
        "speedMs": location.speed_horizontal_ms,
        "vSpeedMs": location.speed_vertical_ms,
        "trackDeg": location.direction_deg,
        "status": location.status,
        "tsS": location.timestamp_s,
    }


def remoteid(node_id: str, t: int, record: RemoteIdRecord, transport: Transport, rssi_dbm: float,
             mac: str | None) -> dict:
    basic = record.basic_ids[0] if record.basic_ids else None
    system = record.system
    message = {
        "type": "remoteid",
        "nodeId": node_id,
        "t": t,
        "transport": str(transport),
        "mac": mac,
        "rssiDb": rssi_dbm,
        "uasId": record.primary_id,
        "idType": ID_TYPES.get(basic.id_type, str(basic.id_type)) if basic else None,
        "uaType": basic.ua_type if basic else None,
        "drone": drone_position(record.location) if record.location else None,
        "pilot": None,
        "operatorId": record.operator_id.operator_id if record.operator_id else None,
        "selfId": record.self_id.description if record.self_id else None,
        "eu": None,
    }
    if system:
        message["pilot"] = {
            "lat": system.operator_latitude,
            "lon": system.operator_longitude,
            "altGeoM": system.operator_altitude_geo_m,
            "source": PILOT_SOURCES.get(system.operator_location_type, "unknown"),
        }
        if system.classification_type == 1:
            message["eu"] = {"category": system.category_eu, "class": system.class_eu}
    return message
