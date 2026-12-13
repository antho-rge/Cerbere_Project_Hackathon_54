package fr.hackathon54.coeur

data class BleAdvertisement(
    val mac: String,
    val name: String?,
    val rssiDbm: Int,
    val serviceUuids: List<String>,
    val manufacturerIds: List<Int>,
    val isLongRange: Boolean,
)

object SightingJournal {
    const val MAX_ENTRIES = 200
    const val REMOTE_ID_SERVICE = "fffa"
    private const val BLUETOOTH_BASE_PREFIX = "0000"
    private const val BLUETOOTH_BASE_SUFFIX = "-0000-1000-8000-00805f9b34fb"

    fun shortUuid(uuid: String): String {
        val lowered = uuid.lowercase()
        val isSixteenBits = lowered.startsWith(BLUETOOTH_BASE_PREFIX) && lowered.endsWith(BLUETOOTH_BASE_SUFFIX)
        return if (isSixteenBits) lowered.substring(BLUETOOTH_BASE_PREFIX.length, BLUETOOTH_BASE_PREFIX.length + 4) else lowered
    }

    fun wifiEntries(sightings: List<AccessPointSighting>, isDrone: (AccessPointSighting) -> Boolean): List<JsonObject> =
        sightings.sortedByDescending { it.rssiDbm }.take(MAX_ENTRIES).map { sighting ->
            buildMap {
                put("mac", sighting.bssid.lowercase())
                put("ssid", sighting.ssid)
                put("freqHz", sighting.frequencyMhz * 1_000_000L)
                put("bwHz", sighting.channelWidthHz)
                put("rssiDb", sighting.rssiDbm)
                sighting.security?.let { put("security", it) }
                if (isDrone(sighting)) put("isDrone", true)
            }
        }
}

class BleWindow(private val maxEntries: Int = SightingJournal.MAX_ENTRIES) {
    private class Heard(var name: String?, var strongestRssiDbm: Int, var isLongRange: Boolean) {
        var count = 0
        val serviceUuids = sortedSetOf<String>()
        val manufacturerIds = sortedSetOf<Int>()
    }

    private val heard = linkedMapOf<String, Heard>()

    val size: Int get() = heard.size

    fun note(advertisement: BleAdvertisement) {
        val entry = heard.getOrPut(advertisement.mac.lowercase()) {
            Heard(advertisement.name, advertisement.rssiDbm, advertisement.isLongRange)
        }
        entry.count += 1
        entry.name = advertisement.name ?: entry.name
        entry.strongestRssiDbm = maxOf(entry.strongestRssiDbm, advertisement.rssiDbm)
        entry.isLongRange = entry.isLongRange || advertisement.isLongRange
        entry.serviceUuids.addAll(advertisement.serviceUuids.map(SightingJournal::shortUuid))
        entry.manufacturerIds.addAll(advertisement.manufacturerIds)
    }

    fun drain(): List<JsonObject> {
        val entries = heard.entries.sortedByDescending { it.value.strongestRssiDbm }.take(maxEntries).map { (mac, entry) ->
            buildMap {
                put("mac", mac)
                put("name", entry.name)
                put("rssiDb", entry.strongestRssiDbm)
                put("count", entry.count)
                if (entry.serviceUuids.isNotEmpty()) put("serviceUuids", entry.serviceUuids.toList())
                if (entry.manufacturerIds.isNotEmpty()) put("manufacturerIds", entry.manufacturerIds.toList())
                if (SightingJournal.REMOTE_ID_SERVICE in entry.serviceUuids) put("isRemoteId", true)
                if (entry.isLongRange) put("isLongRange", true)
            }
        }
        heard.clear()
        return entries
    }
}
