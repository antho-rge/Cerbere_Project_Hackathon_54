package fr.hackathon54.coeur

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SightingJournalTest {
    private fun accessPoint(bssid: String, ssid: String?, rssiDbm: Int, frequencyMhz: Int = 2437) =
        AccessPointSighting(bssid, ssid, rssiDbm, frequencyMhz, 20_000_000L, emptyList(), "WPA2")

    private fun advertisement(mac: String, rssiDbm: Int, name: String? = null, services: List<String> = emptyList(), makers: List<Int> = emptyList()) =
        BleAdvertisement(mac, name, rssiDbm, services, makers, false)

    @Test
    fun everyAccessPointIsLoggedAndDronesAreFlagged() {
        val sensor = DroneSensor("t-test")
        val message = sensor.journalOfScan(
            listOf(accessPoint("f4:ca:e5:00:00:01", "Freebox-12", -70), accessPoint("60:60:1F:AA:BB:CC", "Mavic_Air_1234", -55), accessPoint("8e:bf:ea:00:00:02", null, -90, 5180)),
            1_797_000_000_000L,
        )!!
        assertEquals("sightings", message["type"])
        assertFalse(message.containsKey("ble"))
        @Suppress("UNCHECKED_CAST")
        val wifi = message["wifi"] as List<JsonObject>
        assertEquals(listOf("60:60:1f:aa:bb:cc", "f4:ca:e5:00:00:01", "8e:bf:ea:00:00:02"), wifi.map { it["mac"] })
        assertEquals(true, wifi[0]["isDrone"])
        assertFalse(wifi[1].containsKey("isDrone"))
        assertNull(wifi[2]["ssid"])
        assertEquals(5_180_000_000L, wifi[2]["freqHz"])
        assertEquals(3, sensor.counters.journalAccessPoints)
    }

    @Test
    fun emptyScanSendsNothing() {
        assertNull(DroneSensor("t-test").journalOfScan(emptyList(), 0L))
        assertNull(DroneSensor("t-test").journalOfBle(BleWindow(), 0L))
    }

    @Test
    fun bluetoothAdvertisementsAreGroupedByAddress() {
        val window = BleWindow()
        window.note(advertisement("AA:BB:CC:00:00:01", -80, services = listOf("0000fffa-0000-1000-8000-00805f9b34fb"), makers = listOf(2250)))
        window.note(advertisement("aa:bb:cc:00:00:01", -62, name = "Mavic"))
        window.note(advertisement("aa:bb:cc:00:00:02", -70, services = listOf("12345678-1234-1234-1234-123456789abc")))
        val entries = window.drain()
        assertEquals(2, entries.size)
        val drone = entries[0]
        assertEquals("aa:bb:cc:00:00:01", drone["mac"])
        assertEquals(-62, drone["rssiDb"])
        assertEquals(2, drone["count"])
        assertEquals("Mavic", drone["name"])
        assertEquals(listOf("fffa"), drone["serviceUuids"])
        assertEquals(listOf(2250), drone["manufacturerIds"])
        assertEquals(true, drone["isRemoteId"])
        assertEquals(listOf("12345678-1234-1234-1234-123456789abc"), entries[1]["serviceUuids"])
        assertEquals(0, window.size)
    }

    @Test
    fun onlyTheStrongestEntriesAreKept() {
        val window = BleWindow(maxEntries = 2)
        listOf(-90, -40, -60).forEachIndexed { index, rssi -> window.note(advertisement("aa:00:00:00:00:0$index", rssi)) }
        assertEquals(listOf(-40, -60), window.drain().map { it["rssiDb"] })
        val many = (0 until 250).map { accessPoint("f4:ca:e5:00:%02x:01".format(it), "Box$it", -30 - it / 3) }
        assertEquals(SightingJournal.MAX_ENTRIES, SightingJournal.wifiEntries(many) { false }.size)
    }

    @Test
    fun journalMessageIsValidJson() {
        val window = BleWindow()
        window.note(advertisement("aa:bb:cc:00:00:01", -80, name = "Montre \"A\""))
        val text = Json.write(DroneSensor("t-test").journalOfBle(window, 12L))
        assertTrue(text.startsWith("{\"type\":\"sightings\",\"nodeId\":\"t-test\",\"t\":12,\"ble\":[{"))
        assertTrue(text.contains("\\\"A\\\""))
    }
}
