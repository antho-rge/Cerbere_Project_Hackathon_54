package fr.hackathon54.coeur

import fr.hackathon54.coeur.remoteid.InformationElement
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OrdersTest {
    private fun accessPoint(bssid: String, ssid: String?, rssiDbm: Int, frequencyMhz: Int = 2437, elements: List<InformationElement> = emptyList()) =
        AccessPointSighting(bssid, ssid, rssiDbm, frequencyMhz, 20_000_000L, elements, "WPA2")

    private fun follow(mac: String, durationMs: Long? = 10_000) = OrderRequest("o-1", OrderBook.FOLLOW_MAC, mac, null, null, durationMs)

    @Test
    fun tokenIsReadFromThePairingAddressAndSentInHello() {
        val address = ServerAddress.parse("https://189-105-62-106.sslip.io/?agent=telephone&jeton=abc123")!!
        assertEquals("abc123", address.token)
        assertEquals("wss://189-105-62-106.sslip.io/ws", address.webSocketUrl)
        assertTrue(address.mapUrl.endsWith("&jeton=abc123"))
        assertNull(ServerAddress.parse("192.168.1.20")!!.token)
        val radios = RadioCapabilities(true, true, false, false, true, isWifiScanThrottled = true, wifiBands = listOf("2,4", "5"))
        val hello = Protocol.hello("tel-1", "Alpha", radios, "0.2", address.token)
        assertEquals("abc123", hello["token"])
        val caps = hello["caps"] as Map<*, *>
        assertEquals(listOf("watchBand", "followMac"), caps["orders"])
        assertEquals("omni", (caps["antenna"] as Map<*, *>)["kind"])
        assertFalse(Protocol.hello("tel-1", "Alpha", radios, "0.2").containsKey("token"))
    }

    @Test
    fun unsupportedOrderIsRefusedWithAReason() {
        val book = OrderBook("tel-1")
        val answer = book.accept(OrderRequest("o-9", "captureIq", null, null, null, 500), 0).single()
        assertEquals("refused", answer["status"])
        assertTrue((answer["reason"] as String).contains("captureIq"))
        assertFalse(book.isBusy)
        assertEquals("refused", book.accept(follow(""), 0).single()["status"])
    }

    @Test
    fun followedAddressIsReportedEvenWhenItIsNotAKnownDrone() {
        val sensor = DroneSensor("tel-1")
        assertTrue(sensor.onAccessPoint(accessPoint("aa:bb:cc:00:00:01", "Livebox-1234", -60), 1_000).isEmpty())
        assertEquals("running", sensor.orders.accept(follow("AA:BB:CC:00:00:01"), 2_000).single()["status"])
        val reported = sensor.onAccessPoint(accessPoint("aa:bb:cc:00:00:01", "Livebox-1234", -58), 3_000).single()
        assertEquals("detection", reported["type"])
        assertEquals("aa:bb:cc:00:00:01", reported["mac"])
        assertEquals("adresse suivie sur ordre", reported["reason"])
        assertEquals("WPA2", reported["security"])
        assertTrue(sensor.onAccessPoint(accessPoint("aa:bb:cc:00:00:02", "Autre", -40), 3_100).isEmpty())
        sensor.onAccessPoint(accessPoint("aa:bb:cc:00:00:01", "Livebox-1234", -71), 5_000)
        assertEquals(listOf("running"), sensor.orders.tick(8_000).map { it["status"] })
        val done = sensor.orders.tick(12_000).single()
        assertEquals("done", done["status"])
        val result = done["result"] as Map<*, *>
        assertEquals(2, result["sightings"])
        assertEquals(-71, result["lastRssiDbm"])
        assertEquals(-58, result["maxRssiDbm"])
        assertFalse(sensor.orders.isBusy)
        assertTrue(sensor.onAccessPoint(accessPoint("aa:bb:cc:00:00:01", "Livebox-1234", -58), 13_000).isEmpty())
    }

    @Test
    fun watchBandSummarisesTheAccessPointsOfTheBand() {
        val sensor = DroneSensor("tel-1")
        sensor.orders.accept(OrderRequest("o-2", OrderBook.WATCH_BAND, null, 5_100_000_000L, 5_900_000_000L, 4_000), 0)
        assertTrue(sensor.onAccessPoint(accessPoint("aa:00:00:00:00:01", "Box", -70, 5180), 100).isEmpty())
        assertEquals(1, sensor.onAccessPoint(accessPoint("90:03:b7:00:00:02", "ANAFI-0001", -55, 5745), 200).size)
        sensor.onAccessPoint(accessPoint("aa:00:00:00:00:03", "Hors bande", -30, 2412), 300)
        val result = sensor.orders.tick(4_000).single()["result"] as Map<*, *>
        assertEquals(2, result["accessPoints"])
        assertEquals(1, result["droneAccessPoints"])
        assertTrue((result["strongest"] as String).startsWith("ANAFI-0001 90:03:b7:00:00:02 -55 dBm 5745 MHz"))
    }

    @Test
    fun cancelledOrderStopsSilently() {
        val book = OrderBook("tel-1")
        book.accept(follow("aa:bb:cc:00:00:01"), 0)
        book.cancel("o-1")
        assertFalse(book.isBusy)
        assertTrue(book.tick(60_000).isEmpty())
    }

    @Test
    fun djiDroneIdElementNamesADjiWhateverTheSsid() {
        val sensor = DroneSensor("tel-1")
        val element = InformationElement(221, byteArrayOf(0x26, 0x37, 0x12, 0x58, 0x62, 0x13, 0x10, 0x01))
        val detection = sensor.onAccessPoint(accessPoint("aa:bb:cc:00:00:07", "MonReseau", -64, 2462, listOf(element)), 1_000).single()
        assertEquals("DJI", detection["vendor"])
        assertEquals("dji", detection["signature"])
        assertEquals(0.95, detection["confidence"])
    }
}
