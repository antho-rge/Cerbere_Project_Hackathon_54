package fr.hackathon54.coeur

import fr.hackathon54.coeur.remoteid.Astm
import fr.hackathon54.coeur.remoteid.BasicId
import fr.hackathon54.coeur.remoteid.DecodeError
import fr.hackathon54.coeur.remoteid.FrenchBeaconDecoder
import fr.hackathon54.coeur.remoteid.FrenchBeaconDecoder.Tag
import fr.hackathon54.coeur.remoteid.IdType
import fr.hackathon54.coeur.remoteid.InformationElement
import fr.hackathon54.coeur.remoteid.Location
import fr.hackathon54.coeur.remoteid.OperatorId
import fr.hackathon54.coeur.remoteid.OperatorLocationType
import fr.hackathon54.coeur.remoteid.RemoteIdRecord
import fr.hackathon54.coeur.remoteid.SelfId
import fr.hackathon54.coeur.remoteid.SystemMessage
import fr.hackathon54.coeur.remoteid.Transport
import fr.hackathon54.coeur.remoteid.Transports
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RemoteIdDecoderTest {
    private val epsilon = 1e-7

    @Test
    fun basicIdReference() {
        assertEquals(BasicId(IdType.SERIAL_NUMBER, 2, "1581F5FJD239C00DW22E"), Astm.decodeSingle(Vectors.bytes("basic_id")))
    }

    @Test
    fun locationReference() {
        val message = Astm.decodeSingle(Vectors.bytes("location")) as Location
        assertEquals(2, message.status)
        assertEquals(Vectors.reference("latitude"), message.latitude!!, epsilon)
        assertEquals(Vectors.reference("longitude"), message.longitude!!, epsilon)
        assertEquals(Vectors.reference("direction"), message.directionDeg!!, 0.0)
        assertEquals(Vectors.reference("speed_horizontal"), message.speedHorizontalMs!!, 0.0)
        assertEquals(Vectors.reference("speed_vertical"), message.speedVerticalMs!!, 0.0)
        assertEquals(Vectors.reference("altitude_baro"), message.altitudeBaroM!!, 0.0)
        assertEquals(Vectors.reference("altitude_geo"), message.altitudeGeoM!!, 0.0)
        assertEquals(Vectors.reference("height"), message.heightM!!, 0.0)
        assertEquals(Vectors.reference("timestamp"), message.timestampS!!, 0.0)
        assertFalse(message.isHeightOverGround)
    }

    @Test
    fun systemReference() {
        val message = Astm.decodeSingle(Vectors.bytes("system")) as SystemMessage
        assertEquals(OperatorLocationType.LIVE_GNSS, message.operatorLocationType)
        assertEquals(Vectors.reference("operator_latitude"), message.operatorLatitude!!, epsilon)
        assertEquals(Vectors.reference("operator_longitude"), message.operatorLongitude!!, epsilon)
        assertEquals(Vectors.reference("operator_altitude_geo"), message.operatorAltitudeGeoM!!, 0.0)
        assertEquals(Vectors.reference("system_timestamp").toLong(), message.timestampUnixS - 1546300800L)
        assertEquals(1, message.categoryEu)
        assertEquals(2, message.classEu)
    }

    @Test
    fun selfIdAndOperatorIdReference() {
        assertEquals(SelfId(0, "Essai hackathon 54"), Astm.decodeSingle(Vectors.bytes("self_id")))
        assertEquals(OperatorId(0, "FRAabcdefgh12345"), Astm.decodeSingle(Vectors.bytes("operator_id")))
    }

    @Test
    fun messagePackReference() {
        val messages = Astm.decodeMessages(Vectors.bytes("message_pack"))
        assertEquals(
            listOf(BasicId::class, Location::class, SelfId::class, SystemMessage::class, OperatorId::class),
            messages.map { it::class },
        )
    }

    @Test
    fun wifiBeaconReference() {
        val frame = Transports.decodeWifiFrame(Vectors.bytes("wifi_beacon_frame"))
        assertNotNull(frame)
        assertEquals(Transport.WIFI_BEACON, frame!!.transport)
        assertEquals("RID-TEST", frame.ssid)
        assertEquals("02:11:22:33:44:55", frame.mac)
        assertEquals(7, frame.counter)
        assertEquals(5, frame.messages.size)
    }

    @Test
    fun wifiBeaconThroughAndroidStyleElements() {
        val beacon = Vectors.bytes("wifi_beacon_frame")
        val elements = Transports.parseInformationElements(beacon.copyOfRange(36, beacon.size))
        val frame = Transports.decodeInformationElements(elements, "02:11:22:33:44:55")
        assertEquals(Transport.WIFI_BEACON, frame!!.transport)
        assertEquals("RID-TEST", frame.ssid)
        assertNull(frame.channel)
        val record = RemoteIdRecord().apply { absorbAll(frame.messages) }
        assertEquals("1581F5FJD239C00DW22E", record.primaryId)
        assertEquals(Vectors.reference("latitude"), record.location!!.latitude!!, epsilon)
    }

    @Test
    fun wifiNanReference() {
        val frame = Transports.decodeWifiFrame(Vectors.bytes("wifi_nan_action_frame"))
        assertEquals(Transport.WIFI_NAN, frame!!.transport)
        assertEquals(9, frame.counter)
        assertTrue(frame.messages[1] is Location)
    }

    @Test
    fun nanServiceInfoAsDeliveredByWifiAware() {
        val info = byteArrayOf(9) + Vectors.bytes("message_pack")
        val frame = Transports.decodeNanServiceInfo(info, "nan-1")
        assertEquals(Transport.WIFI_NAN, frame.transport)
        assertEquals(9, frame.counter)
        assertEquals(5, frame.messages.size)
    }

    @Test
    fun nanServiceIdIsHashOfOpenDroneIdName() {
        assertEquals("88:69:19:9d:92:09", Transports.formatMac(Transports.NAN_SERVICE_ID))
    }

    @Test
    fun bleServiceDataRoundTrip() {
        val payload = Transports.buildBleServiceData(42, Vectors.bytes("location"))
        val frame = Transports.decodeBleServiceData(payload)
        assertEquals(42, frame.counter)
        assertEquals(Astm.decodeSingle(Vectors.bytes("location")), frame.messages[0])
    }

    @Test
    fun vendorElementRoundTrip() {
        val element = Transports.buildVendorElement(3, Vectors.bytes("message_pack"))
        val elements = Transports.parseInformationElements(byteArrayOf(0, 4) + "RID-".toByteArray() + element)
        val frame = Transports.decodeInformationElements(elements)
        assertEquals("RID-", frame!!.ssid)
        assertEquals(3, frame.counter)
        assertEquals(5, frame.messages.size)
    }

    @Test(expected = DecodeError::class)
    fun shortMessageIsRejected() {
        Astm.decodeMessages(ByteArray(10))
    }

    @Test(expected = DecodeError::class)
    fun serviceDataWithoutAppCodeIsRejected() {
        Transports.decodeBleServiceData(byteArrayOf(0x0C, 1) + Vectors.bytes("location"))
    }

    @Test
    fun truncatedElementsStopCleanly() {
        val elements = Transports.parseInformationElements(byteArrayOf(0, 4, 'R'.code.toByte(), 'I'.code.toByte(), 221.toByte(), 40, 1))
        assertEquals(1, elements.size)
        assertNull(Transports.decodeInformationElements(elements))
    }

    @Test
    fun frenchBeaconRoundTrip() {
        val body = FrenchBeaconDecoder.encodeBody(
            listOf(
                Tag.VERSION to byteArrayOf(1),
                Tag.FRENCH_ID to "PARROTANAFI000000000000000TEST".toByteArray(),
                Tag.LATITUDE to FrenchBeaconDecoder.bigEndian(4869210, 4),
                Tag.LONGITUDE to FrenchBeaconDecoder.bigEndian(618440, 4),
                Tag.ALTITUDE to FrenchBeaconDecoder.bigEndian(310, 2),
                Tag.HEIGHT to FrenchBeaconDecoder.bigEndian(-5, 2),
                Tag.TAKEOFF_LATITUDE to FrenchBeaconDecoder.bigEndian(4869100, 4),
                Tag.TAKEOFF_LONGITUDE to FrenchBeaconDecoder.bigEndian(-618300, 4),
                Tag.SPEED to byteArrayOf(12),
                Tag.HEADING to FrenchBeaconDecoder.bigEndian(270, 2),
            ),
        )
        val beacon = FrenchBeaconDecoder.decode(listOf(InformationElement(221, body)))!!
        assertEquals("PARROTANAFI000000000000000TEST", beacon.primaryId)
        assertEquals(48.6921, beacon.latitude!!, 1e-9)
        assertEquals(6.1844, beacon.longitude!!, 1e-9)
        assertEquals(-6.183, beacon.takeoffLongitude!!, 1e-9)
        assertEquals(310, beacon.altitudeM)
        assertEquals(-5, beacon.heightM)
        assertEquals(12, beacon.speedMs)
        assertEquals(270, beacon.headingDeg)
    }
}
