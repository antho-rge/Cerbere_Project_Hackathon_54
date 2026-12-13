package fr.hackathon54.coeur

import fr.hackathon54.coeur.remoteid.FrenchBeacon
import fr.hackathon54.coeur.remoteid.IdType
import fr.hackathon54.coeur.remoteid.Location
import fr.hackathon54.coeur.remoteid.OperatorLocationType
import fr.hackathon54.coeur.remoteid.RemoteIdRecord
import fr.hackathon54.coeur.remoteid.Transport

data class Pose(
    val lat: Double,
    val lon: Double,
    val altM: Double? = null,
    val accM: Double? = null,
    val headingDeg: Double? = null,
    val pitchDeg: Double? = null,
    val rollDeg: Double? = null,
    val headingAccDeg: Double? = null,
)

data class RadioCapabilities(
    val hasWifi: Boolean,
    val hasBle: Boolean,
    val hasBleLongRange: Boolean,
    val hasWifiAware: Boolean,
    val hasWifiInformationElements: Boolean,
    val isWifiScanThrottled: Boolean? = null,
    val wifiBands: List<String> = emptyList(),
)

object Protocol {
    const val AGENT_CLASS = "phone-wifi"
    const val NOISE_FLOOR_DBM = -97.0
    const val BLE_ADVERTISING_CENTER_HZ = 2_440_000_000L
    const val BLE_ADVERTISING_SPAN_HZ = 80_000_000L
    const val WIFI_CHANNEL_WIDTH_HZ = 20_000_000L
    const val UNKNOWN_RSSI_DBM = -100.0

    private val pilotSources = mapOf(
        OperatorLocationType.TAKEOFF to "takeoff",
        OperatorLocationType.LIVE_GNSS to "live",
        OperatorLocationType.FIXED to "fixed",
    )
    private val idTypes = mapOf(
        IdType.NONE to "none",
        IdType.SERIAL_NUMBER to "serial",
        IdType.CAA_REGISTRATION to "caa",
        IdType.UTM_UUID to "utm",
        IdType.SPECIFIC_SESSION to "session",
    )

    fun hello(nodeId: String, name: String, radios: RadioCapabilities, appVersion: String, token: String? = null): JsonObject = buildMap {
        put("type", "hello")
        put("nodeId", nodeId)
        put("name", name)
        put("kind", "phone")
        put("agentClass", AGENT_CLASS)
        token?.let { put("token", it) }
        put("caps", mapOf(
            "sdr" to "none",
            "iq" to false,
            "calDbm" to 0,
            "remoteId" to true,
            "radios" to listOfNotNull("wifi".takeIf { radios.hasWifi }, "ble".takeIf { radios.hasBle }),
            "bleLongRange" to radios.hasBleLongRange,
            "wifiAware" to radios.hasWifiAware,
            "wifiInformationElements" to radios.hasWifiInformationElements,
            "wifiScanThrottled" to radios.isWifiScanThrottled,
            "wifiBands" to radios.wifiBands,
            "antenna" to mapOf("kind" to "omni", "gainDbi" to 0, "beamwidthDeg" to 360, "frontBackDb" to 0),
            "orders" to OrderBook.SUPPORTED,
            "app" to "agent-telephone $appVersion",
        ))
    }

    fun orderStatus(
        orderId: String,
        nodeId: String,
        status: String,
        progress: Double? = null,
        result: JsonObject? = null,
        reason: String? = null,
    ): JsonObject = mapOf(
        "type" to "orderStatus",
        "orderId" to orderId,
        "nodeId" to nodeId,
        "status" to status,
        "progress" to progress?.let { round(it, 2) },
        "result" to result,
        "reason" to reason,
    )

    fun ping(t0: Long): JsonObject = mapOf("type" to "ping", "t0" to t0)

    fun sightings(nodeId: String, t: Long, wifi: List<JsonObject>, ble: List<JsonObject>): JsonObject = buildMap {
        put("type", "sightings")
        put("nodeId", nodeId)
        put("t", t)
        if (wifi.isNotEmpty()) put("wifi", wifi)
        if (ble.isNotEmpty()) put("ble", ble)
    }

    fun clock(nodeId: String, offsetMs: Double, delayMs: Double): JsonObject =
        mapOf("type" to "clock", "nodeId" to nodeId, "offsetMs" to offsetMs, "delayMs" to delayMs)

    fun pose(nodeId: String, t: Long, pose: Pose): JsonObject = buildMap {
        put("type", "pose")
        put("nodeId", nodeId)
        put("t", t)
        put("lat", pose.lat)
        put("lon", pose.lon)
        pose.altM?.let { put("altM", round(it, 1)) }
        pose.accM?.let { put("accM", round(it, 1)) }
        pose.headingDeg?.let { put("headingDeg", round(it, 1)) }
        pose.pitchDeg?.let { put("pitchDeg", round(it, 1)) }
        pose.rollDeg?.let { put("rollDeg", round(it, 1)) }
        pose.headingAccDeg?.let { put("headingAccDeg", round(it, 1)) }
    }

    fun snr(rssiDbm: Double): Double = round(rssiDbm - NOISE_FLOOR_DBM, 1)

    fun remoteIdDetection(
        nodeId: String,
        t: Long,
        transport: Transport,
        rssiDbm: Double,
        freqHz: Long,
        bwHz: Long,
        mac: String?,
        uasId: String?,
    ): JsonObject {
        val isWifi = transport != Transport.BLE_LEGACY && transport != Transport.BLE_LONG_RANGE
        return mapOf(
            "type" to "detection",
            "nodeId" to nodeId,
            "t" to t,
            "freqHz" to freqHz,
            "bwHz" to bwHz,
            "rssiDb" to rssiDbm,
            "snrDb" to snr(rssiDbm),
            "signature" to if (isWifi) "wifi" else "unknown",
            "confidence" to 0.99,
            "source" to "remoteid",
            "transport" to transport.wireName,
            "mac" to mac,
            "uasId" to uasId,
        )
    }

    fun accessPointDetection(
        nodeId: String,
        t: Long,
        rssiDbm: Double,
        freqHz: Long,
        bwHz: Long,
        bssid: String,
        ssid: String?,
        match: DroneWifiMatch,
        security: String? = null,
    ): JsonObject = mapOf(
        "type" to "detection",
        "nodeId" to nodeId,
        "t" to t,
        "freqHz" to freqHz,
        "bwHz" to bwHz,
        "rssiDb" to rssiDbm,
        "snrDb" to snr(rssiDbm),
        "signature" to match.signature,
        "confidence" to match.confidence,
        "source" to "wifi-ap",
        "mac" to bssid,
        "ssid" to ssid,
        "vendor" to match.vendor,
        "model" to match.model,
        "reason" to match.reason,
        "security" to security,
    )

    fun amplitude(nodeId: String, t0: Long, freqHz: Long, bwHz: Long, rssiDbm: Double): JsonObject = mapOf(
        "type" to "amplitude",
        "nodeId" to nodeId,
        "t0" to t0,
        "dtMs" to 1000,
        "freqHz" to freqHz,
        "bwHz" to bwHz,
        "samplesDb" to listOf(rssiDbm),
        "noiseFloorDb" to NOISE_FLOOR_DBM,
    )

    fun remoteId(
        nodeId: String,
        t: Long,
        record: RemoteIdRecord,
        transport: Transport,
        rssiDbm: Double,
        mac: String?,
        isRssiKnown: Boolean,
    ): JsonObject {
        val basic = record.basicIds.firstOrNull()
        val system = record.system
        val location = record.location
        return buildMap {
            put("type", "remoteid")
            put("nodeId", nodeId)
            put("t", t)
            put("transport", transport.wireName)
            put("mac", mac)
            put("rssiDb", rssiDbm)
            if (!isRssiKnown) put("isRssiKnown", false)
            put("uasId", record.primaryId)
            put("idType", basic?.let { idTypes[it.idType] ?: it.idType.toString() })
            put("uaType", basic?.uaType)
            put("drone", location?.let(::dronePosition))
            put("pilot", system?.let {
                mapOf(
                    "lat" to it.operatorLatitude,
                    "lon" to it.operatorLongitude,
                    "altGeoM" to it.operatorAltitudeGeoM,
                    "source" to (pilotSources[it.operatorLocationType] ?: "unknown"),
                )
            })
            put("operatorId", record.operatorId?.operatorId)
            put("selfId", record.selfId?.description)
            put("eu", system?.takeIf { it.classificationType == 1 }?.let { mapOf("category" to it.categoryEu, "class" to it.classEu) })
        }
    }

    fun frenchBeaconRemoteId(nodeId: String, t: Long, beacon: FrenchBeacon, rssiDbm: Double, mac: String?): JsonObject = mapOf(
        "type" to "remoteid",
        "nodeId" to nodeId,
        "t" to t,
        "transport" to Transport.WIFI_BEACON_FRANCE.wireName,
        "mac" to mac,
        "rssiDb" to rssiDbm,
        "uasId" to beacon.primaryId,
        "idType" to if (beacon.ansiId.isNullOrBlank()) "fr" else "serial",
        "uaType" to null,
        "drone" to beacon.latitude?.let {
            mapOf(
                "lat" to beacon.latitude,
                "lon" to beacon.longitude,
                "altGeoM" to beacon.altitudeM,
                "heightM" to beacon.heightM,
                "heightRef" to "takeoff",
                "speedMs" to beacon.speedMs,
                "trackDeg" to beacon.headingDeg,
            )
        },
        "pilot" to beacon.takeoffLatitude?.let {
            mapOf("lat" to beacon.takeoffLatitude, "lon" to beacon.takeoffLongitude, "source" to "takeoff")
        },
        "operatorId" to null,
        "selfId" to beacon.frenchId,
        "eu" to null,
    )

    fun setCapturePoint(input: CapturePointInput): JsonObject = control(mapOf(
        "action" to "setCapturePoint",
        "point" to mapOf(
            "targetNodeId" to input.targetNodeId,
            "name" to input.name.trim(),
            "lat" to round(input.fix.lat, 7),
            "lon" to round(input.fix.lon, 7),
            "altM" to input.fix.altM?.let { round(it, 1) },
            "accM" to round(input.fix.accM, 1),
            "aimAzimuthDeg" to input.aimAzimuthDeg?.takeIf { input.antenna.antenna.isDirective }?.let { round(HeadingAverager.normalizeDegrees(it), 1) },
            "antenna" to antennaOf(input.antenna.antenna),
            "antennaLabel" to input.antenna.label,
        ),
    ))

    fun clearCapturePoint(targetNodeId: String): JsonObject =
        control(mapOf("action" to "clearCapturePoint", "targetNodeId" to targetNodeId))

    private fun control(command: JsonObject): JsonObject = mapOf("type" to "control", "command" to command)

    private fun antennaOf(antenna: Antenna): JsonObject = mapOf(
        "kind" to antenna.kind,
        "gainDbi" to antenna.gainDbi,
        "beamwidthDeg" to antenna.beamwidthDeg,
        "frontBackDb" to antenna.frontBackDb,
    )

    private fun dronePosition(location: Location): JsonObject = mapOf(
        "lat" to location.latitude,
        "lon" to location.longitude,
        "altGeoM" to location.altitudeGeoM,
        "altBaroM" to location.altitudeBaroM,
        "heightM" to location.heightM,
        "heightRef" to if (location.isHeightOverGround) "ground" else "takeoff",
        "speedMs" to location.speedHorizontalMs,
        "vSpeedMs" to location.speedVerticalMs,
        "trackDeg" to location.directionDeg,
        "status" to location.status,
        "tsS" to location.timestampS,
    )

    private fun round(value: Double, decimals: Int): Double {
        val scale = Math.pow(10.0, decimals.toDouble())
        return Math.round(value * scale) / scale
    }
}
