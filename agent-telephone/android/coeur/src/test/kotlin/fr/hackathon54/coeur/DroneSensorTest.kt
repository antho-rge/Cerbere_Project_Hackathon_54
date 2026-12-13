package fr.hackathon54.coeur

import fr.hackathon54.coeur.remoteid.Transports
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DroneSensorTest {
    private fun bleLocation(counter: Int) = BleSighting(
        mac = "60:60:1f:aa:bb:01",
        rssiDbm = -71,
        serviceData = Transports.buildBleServiceData(counter, Vectors.bytes("location")),
        isCodedPhy = false,
    )

    private fun bleBasicId() = BleSighting(
        mac = "60:60:1f:aa:bb:01",
        rssiDbm = -70,
        serviceData = Transports.buildBleServiceData(1, Vectors.bytes("basic_id")),
        isCodedPhy = false,
    )

    @Test
    fun bleLocationGivesDetectionThenRemoteIdWithSerial() {
        val sensor = DroneSensor("tel-1")
        val first = sensor.onBle(bleBasicId(), 1_000)
        assertEquals(listOf("detection"), first.map { it["type"] })
        assertEquals("1581F5FJD239C00DW22E", first[0]["uasId"])
        val second = sensor.onBle(bleLocation(2), 1_600)
        assertEquals(listOf("remoteid"), second.map { it["type"] })
        val remoteId = second[0]
        assertEquals("ble4", remoteId["transport"])
        assertEquals("1581F5FJD239C00DW22E", remoteId["uasId"])
        val drone = remoteId["drone"] as Map<*, *>
        assertEquals(48.6921, drone["lat"] as Double, 1e-7)
        assertNull(remoteId["pilot"])
    }

    @Test
    fun detectionsAreLimitedToOnePerSecondPerEmitter() {
        val sensor = DroneSensor("tel-1")
        val types = (0 until 10).flatMap { index -> sensor.onBle(bleLocation(index), 1_000L + index * 100L) }.map { it["type"] }
        assertEquals(1, types.count { it == "detection" })
        assertEquals(2, types.count { it == "remoteid" })
    }

    @Test
    fun codedPhyIsReportedAsLongRange() {
        val sensor = DroneSensor("tel-1")
        val messages = sensor.onBle(bleLocation(1).copy(isCodedPhy = true), 0)
        assertEquals("ble5lr", messages.first()["transport"])
    }

    @Test
    fun beaconWithAstmElementGivesRemoteIdNotAccessPoint() {
        val beacon = Vectors.bytes("wifi_beacon_frame")
        val elements = Transports.parseInformationElements(beacon.copyOfRange(36, beacon.size))
        val sensor = DroneSensor("tel-1")
        val messages = sensor.onAccessPoint(
            AccessPointSighting("02:11:22:33:44:55", "RID-TEST", -64, 2412, 20_000_000L, elements),
            5_000,
        )
        assertEquals(listOf("detection", "remoteid"), messages.map { it["type"] })
        assertEquals("remoteid", messages[0]["source"])
        assertEquals(2_412_000_000L, messages[0]["freqHz"])
        val pilot = messages[1]["pilot"] as Map<*, *>
        assertEquals("live", pilot["source"])
        assertEquals(mapOf("category" to 1, "class" to 2), messages[1]["eu"])
    }

    @Test
    fun telloAccessPointGivesWifiApDetection() {
        val sensor = DroneSensor("tel-1")
        val messages = sensor.onAccessPoint(AccessPointSighting("60:60:1f:12:34:56", "TELLO-5A1B2C", -58, 2437, 20_000_000L, emptyList()), 0)
        assertEquals(1, messages.size)
        val detection = messages[0]
        assertEquals("wifi-ap", detection["source"])
        assertEquals("Tello", detection["model"])
        assertEquals(-58.0, detection["rssiDb"])
        assertEquals(39.0, detection["snrDb"])
        assertEquals(2_437_000_000L, detection["freqHz"])
    }

    @Test
    fun ordinaryAccessPointIsIgnored() {
        val sensor = DroneSensor("tel-1")
        assertTrue(sensor.onAccessPoint(AccessPointSighting("f4:ca:e5:00:00:01", "Livebox-1234", -40, 2412, 20_000_000L, emptyList()), 0).isEmpty())
        assertEquals(1, sensor.counters.accessPointsSeen)
    }

    @Test
    fun amplitudeTaskAddsSamplesOnMatchingFrequency() {
        val sensor = DroneSensor("tel-1")
        sensor.onTask("amplitude", 2_437_000_000L, 20_000_000L, 5_000, 0)
        val messages = sensor.onAccessPoint(AccessPointSighting("60:60:1f:12:34:56", "TELLO-5A1B2C", -58, 2437, 20_000_000L, emptyList()), 1_000)
        assertEquals(listOf("detection", "amplitude"), messages.map { it["type"] })
        assertEquals(listOf(-58.0), messages[1]["samplesDb"])
        val late = sensor.onAccessPoint(AccessPointSighting("60:60:1f:12:34:56", "TELLO-5A1B2C", -58, 2437, 20_000_000L, emptyList()), 9_000)
        assertEquals(listOf("detection"), late.map { it["type"] })
    }

    @Test
    fun nanSightingGivesRemoteIdWithUnknownRssi() {
        val sensor = DroneSensor("tel-1")
        val messages = sensor.onNan(NanSighting("7", byteArrayOf(3) + Vectors.bytes("message_pack")), 0)
        assertEquals(listOf("remoteid"), messages.map { it["type"] })
        assertEquals("wifi-nan", messages[0]["transport"])
        assertEquals(false, messages[0]["isRssiKnown"])
        assertEquals("FRAabcdefgh12345", messages[0]["operatorId"])
    }

    @Test
    fun garbageIsCountedNotThrown() {
        val sensor = DroneSensor("tel-1")
        val messages = sensor.onBle(BleSighting("aa", -50, byteArrayOf(0x0D, 1, 2, 3), false), 0)
        assertTrue(messages.isEmpty())
        assertEquals(1, sensor.counters.decodeErrors)
    }
}
