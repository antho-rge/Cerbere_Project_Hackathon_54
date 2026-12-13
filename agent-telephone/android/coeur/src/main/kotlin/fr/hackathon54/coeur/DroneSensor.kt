package fr.hackathon54.coeur

import fr.hackathon54.coeur.remoteid.DecodeError
import fr.hackathon54.coeur.remoteid.FrenchBeaconDecoder
import fr.hackathon54.coeur.remoteid.InformationElement
import fr.hackathon54.coeur.remoteid.Location
import fr.hackathon54.coeur.remoteid.RemoteIdFrame
import fr.hackathon54.coeur.remoteid.RemoteIdRecord
import fr.hackathon54.coeur.remoteid.Transport
import fr.hackathon54.coeur.remoteid.Transports

data class BleSighting(val mac: String, val rssiDbm: Int, val serviceData: ByteArray, val isCodedPhy: Boolean)

data class AccessPointSighting(
    val bssid: String,
    val ssid: String?,
    val rssiDbm: Int,
    val frequencyMhz: Int,
    val channelWidthHz: Long,
    val elements: List<InformationElement>,
    val security: String? = null,
)

data class NanSighting(val peerId: String, val serviceInfo: ByteArray)

data class AmplitudeTask(val centerHz: Long, val spanHz: Long, val untilMs: Long?)

class SensorCounters {
    var bleFrames = 0
    var wifiScans = 0
    var accessPointsSeen = 0
    var droneAccessPoints = 0
    var remoteIdFrames = 0
    var nanFrames = 0
    var decodeErrors = 0
    var journalAccessPoints = 0
    var journalBleEmitters = 0
    val droneIds = linkedSetOf<String>()
}

class DroneSensor(private val nodeId: String) {
    private class Emitter {
        val record = RemoteIdRecord()
        var lastDetectionMs = Long.MIN_VALUE / 2
        var lastRemoteIdMs = Long.MIN_VALUE / 2
    }

    private val emitters = mutableMapOf<String, Emitter>()
    private val lastAccessPointMs = mutableMapOf<String, Long>()
    private var amplitudeTask: AmplitudeTask? = null
    val counters = SensorCounters()
    val orders = OrderBook(nodeId)

    fun onTask(mode: String, centerHz: Long, spanHz: Long, durationMs: Long, nowMs: Long) {
        amplitudeTask = if (mode == "amplitude") {
            AmplitudeTask(centerHz, spanHz, if (durationMs > 0) nowMs + durationMs else null)
        } else {
            null
        }
    }

    fun onBle(sighting: BleSighting, t: Long): List<JsonObject> {
        counters.bleFrames += 1
        orders.isFollowed(RadioSighting(sighting.mac.lowercase(), null, sighting.rssiDbm, BLE_ADVERTISING_MHZ, true))
        val transport = if (sighting.isCodedPhy || sighting.serviceData.size > 27) Transport.BLE_LONG_RANGE else Transport.BLE_LEGACY
        val frame = decodeOrNull { Transports.decodeBleServiceData(sighting.serviceData, transport, sighting.mac) } ?: return emptyList()
        return onRemoteIdFrame(frame, sighting.rssiDbm.toDouble(), true, t)
    }

    fun onNan(sighting: NanSighting, t: Long): List<JsonObject> {
        val frame = decodeOrNull { Transports.decodeNanServiceInfo(sighting.serviceInfo, "nan-${sighting.peerId}") } ?: return emptyList()
        counters.nanFrames += 1
        return onRemoteIdFrame(frame, Protocol.UNKNOWN_RSSI_DBM, false, t)
    }

    fun onWifiScanDone() {
        counters.wifiScans += 1
    }

    fun recognises(sighting: AccessPointSighting): Boolean =
        Transports.hasDjiDroneIdElement(sighting.elements) ||
            DroneAccessPoints.classify(sighting.ssid, sighting.bssid) != null ||
            decodeOrNull { Transports.decodeInformationElements(sighting.elements, sighting.bssid) } != null ||
            decodeOrNull { FrenchBeaconDecoder.decode(sighting.elements) } != null

    fun journalOfScan(sightings: List<AccessPointSighting>, t: Long): JsonObject? {
        val entries = SightingJournal.wifiEntries(sightings, ::recognises)
        if (entries.isEmpty()) return null
        counters.journalAccessPoints += entries.size
        return Protocol.sightings(nodeId, t, entries, emptyList())
    }

    fun journalOfBle(window: BleWindow, t: Long): JsonObject? {
        val entries = window.drain()
        if (entries.isEmpty()) return null
        counters.journalBleEmitters += entries.size
        return Protocol.sightings(nodeId, t, emptyList(), entries)
    }

    fun onAccessPoint(sighting: AccessPointSighting, t: Long): List<JsonObject> {
        counters.accessPointsSeen += 1
        val rssi = sighting.rssiDbm.toDouble()
        val astm = decodeOrNull { Transports.decodeInformationElements(sighting.elements, sighting.bssid) }
        val french = decodeOrNull { FrenchBeaconDecoder.decode(sighting.elements) }
        val recognised = if (Transports.hasDjiDroneIdElement(sighting.elements)) {
            DroneAccessPoints.DJI_DRONE_ID_ELEMENT
        } else {
            DroneAccessPoints.classify(sighting.ssid, sighting.bssid)
        }
        val isDrone = astm != null || french != null || recognised != null
        val isFollowed = orders.isFollowed(RadioSighting(sighting.bssid, sighting.ssid, sighting.rssiDbm, sighting.frequencyMhz, isDrone))
        val match = recognised ?: DroneAccessPoints.FOLLOWED_BY_ORDER.takeIf { isFollowed }
        if (astm != null) {
            val channel = astm.channel ?: DroneAccessPoints.channelOfFrequency(sighting.frequencyMhz)
            return onRemoteIdFrame(astm.copy(channel = channel), rssi, true, t, sighting.frequencyMhz * 1_000_000L)
        }
        if (french == null && match == null) return emptyList()
        if (t - (lastAccessPointMs[sighting.bssid] ?: Long.MIN_VALUE / 2) < DETECTION_PERIOD_MS) return emptyList()
        lastAccessPointMs[sighting.bssid] = t
        val freqHz = sighting.frequencyMhz * 1_000_000L
        val outgoing = mutableListOf<JsonObject>()
        if (french != null) {
            counters.remoteIdFrames += 1
            french.primaryId?.let { counters.droneIds.add(it) }
            outgoing.add(
                Protocol.remoteIdDetection(nodeId, t, Transport.WIFI_BEACON_FRANCE, rssi, freqHz, sighting.channelWidthHz, sighting.bssid, french.primaryId),
            )
            outgoing.add(Protocol.frenchBeaconRemoteId(nodeId, t, french, rssi, sighting.bssid))
        } else if (match != null) {
            if (recognised != null) counters.droneAccessPoints += 1
            outgoing.add(
                Protocol.accessPointDetection(nodeId, t, rssi, freqHz, sighting.channelWidthHz, sighting.bssid, sighting.ssid, match, sighting.security),
            )
        }
        amplitudeFor(freqHz, sighting.channelWidthHz, rssi, t)?.let(outgoing::add)
        return outgoing
    }

    private fun onRemoteIdFrame(
        frame: RemoteIdFrame,
        rssiDbm: Double,
        isRssiKnown: Boolean,
        t: Long,
        wifiFreqHz: Long? = null,
    ): List<JsonObject> {
        counters.remoteIdFrames += 1
        val key = "${frame.transport.wireName}/${frame.mac ?: "inconnu"}"
        val emitter = emitters.getOrPut(key) { Emitter() }
        emitter.record.absorbAll(frame.messages)
        emitter.record.primaryId?.let { counters.droneIds.add(it) }
        val outgoing = mutableListOf<JsonObject>()
        if (isRssiKnown && t - emitter.lastDetectionMs >= DETECTION_PERIOD_MS) {
            emitter.lastDetectionMs = t
            val isBle = frame.transport == Transport.BLE_LEGACY || frame.transport == Transport.BLE_LONG_RANGE
            val freqHz = if (isBle) Protocol.BLE_ADVERTISING_CENTER_HZ else wifiFreqHz ?: channelToHz(frame.channel)
            val bwHz = if (isBle) Protocol.BLE_ADVERTISING_SPAN_HZ else Protocol.WIFI_CHANNEL_WIDTH_HZ
            outgoing.add(Protocol.remoteIdDetection(nodeId, t, frame.transport, rssiDbm, freqHz, bwHz, frame.mac, emitter.record.primaryId))
            amplitudeFor(freqHz, bwHz, rssiDbm, t)?.let(outgoing::add)
        }
        val carriesPosition = frame.messages.any { it is Location }
        if (carriesPosition && emitter.record.location != null && t - emitter.lastRemoteIdMs >= REMOTEID_PERIOD_MS) {
            emitter.lastRemoteIdMs = t
            outgoing.add(Protocol.remoteId(nodeId, t, emitter.record, frame.transport, rssiDbm, frame.mac, isRssiKnown))
        }
        return outgoing
    }

    private fun amplitudeFor(freqHz: Long, bwHz: Long, rssiDbm: Double, t: Long): JsonObject? {
        val task = amplitudeTask ?: return null
        if (task.untilMs != null && t > task.untilMs) {
            amplitudeTask = null
            return null
        }
        val halfSpan = maxOf(task.spanHz, bwHz) / 2
        if (kotlin.math.abs(freqHz - task.centerHz) > halfSpan) return null
        return Protocol.amplitude(nodeId, t, freqHz, bwHz, rssiDbm)
    }

    private inline fun <T> decodeOrNull(decode: () -> T?): T? = try {
        decode()
    } catch (error: DecodeError) {
        counters.decodeErrors += 1
        null
    } catch (error: IndexOutOfBoundsException) {
        counters.decodeErrors += 1
        null
    }

    companion object {
        const val DETECTION_PERIOD_MS = 1000L
        const val REMOTEID_PERIOD_MS = 500L
        const val BLE_ADVERTISING_MHZ = 2440

        fun channelToHz(channel: Int?): Long = when {
            channel == null || channel == 0 -> 2_437_000_000L
            channel == 14 -> 2_484_000_000L
            channel < 14 -> (2407L + 5 * channel) * 1_000_000L
            else -> (5000L + 5 * channel) * 1_000_000L
        }
    }
}
