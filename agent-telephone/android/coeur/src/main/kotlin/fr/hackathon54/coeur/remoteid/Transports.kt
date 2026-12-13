package fr.hackathon54.coeur.remoteid

import java.security.MessageDigest

enum class Transport(val wireName: String) {
    BLE_LEGACY("ble4"),
    BLE_LONG_RANGE("ble5lr"),
    WIFI_BEACON("wifi-beacon"),
    WIFI_NAN("wifi-nan"),
    WIFI_BEACON_FRANCE("wifi-beacon-fr"),
}

data class RemoteIdFrame(
    val transport: Transport,
    val counter: Int,
    val messages: List<RemoteIdMessage>,
    val mac: String? = null,
    val ssid: String? = null,
    val channel: Int? = null,
)

data class InformationElement(val id: Int, val body: ByteArray)

object Transports {
    const val ASTM_SERVICE_UUID16 = 0xFFFA
    const val ASTM_SERVICE_UUID128 = "0000fffa-0000-1000-8000-00805f9b34fb"
    const val ASTM_APP_CODE = 0x0D
    const val VENDOR_SPECIFIC_IE = 221
    const val NAN_SERVICE_NAME = "org.opendroneid.remoteid"
    private val ASTM_WIFI_OUI = byteArrayOf(0xFA.toByte(), 0x0B, 0xBC.toByte())
    private val DJI_DRONE_ID_OUI = byteArrayOf(0x26, 0x37, 0x12)
    private const val ASTM_WIFI_OUI_TYPE = 0x0D
    private const val SSID_IE = 0
    private const val DS_PARAMETER_IE = 3
    private const val MAC_HEADER_SIZE = 24
    private const val BEACON_FIXED_SIZE = 12
    private const val BEACON_FRAME_CONTROL = 0x80
    private const val ACTION_FRAME_CONTROL = 0xD0
    private const val PUBLIC_ACTION_CATEGORY = 0x04
    private const val VENDOR_SPECIFIC_ACTION = 0x09
    private val WFA_OUI = byteArrayOf(0x50, 0x6F, 0x9A.toByte())
    private const val NAN_OUI_TYPE = 0x13
    private const val NAN_SERVICE_DESCRIPTOR_ATTRIBUTE = 0x03
    private const val NAN_SERVICE_INFO_PRESENT = 0x10

    val NAN_SERVICE_ID: ByteArray =
        MessageDigest.getInstance("SHA-256").digest(NAN_SERVICE_NAME.toByteArray()).copyOfRange(0, 6)

    fun decodeBleServiceData(payload: ByteArray, transport: Transport = Transport.BLE_LEGACY, mac: String? = null): RemoteIdFrame {
        if (payload.size < 2 || payload.u8(0) != ASTM_APP_CODE) throw DecodeError("service data 0xFFFA sans code application 0x0D")
        return RemoteIdFrame(transport, payload.u8(1), Astm.decodeMessages(payload.copyOfRange(2, payload.size)), mac)
    }

    fun buildBleServiceData(counter: Int, message: ByteArray): ByteArray =
        byteArrayOf(ASTM_APP_CODE.toByte(), (counter and 0xFF).toByte()) + message

    fun parseInformationElements(data: ByteArray): List<InformationElement> {
        val elements = mutableListOf<InformationElement>()
        var offset = 0
        while (offset + 2 <= data.size) {
            val length = data.u8(offset + 1)
            val end = offset + 2 + length
            if (end > data.size) break
            elements.add(InformationElement(data.u8(offset), data.copyOfRange(offset + 2, end)))
            offset = end
        }
        return elements
    }

    fun decodeInformationElements(elements: List<InformationElement>, mac: String? = null): RemoteIdFrame? {
        var ssid: String? = null
        var channel: Int? = null
        var frame: RemoteIdFrame? = null
        for (element in elements) {
            when {
                element.id == SSID_IE -> ssid = String(element.body, Charsets.UTF_8)
                element.id == DS_PARAMETER_IE && element.body.isNotEmpty() -> channel = element.body.u8(0)
                element.id == VENDOR_SPECIFIC_IE && isAstmVendorElement(element.body) -> frame = RemoteIdFrame(
                    Transport.WIFI_BEACON,
                    element.body.u8(4),
                    Astm.decodeMessages(element.body.copyOfRange(5, element.body.size)),
                )
            }
        }
        return frame?.copy(mac = mac, ssid = ssid, channel = channel)
    }

    fun isAstmVendorElement(body: ByteArray): Boolean =
        body.size > 5 && body.copyOfRange(0, 3).contentEquals(ASTM_WIFI_OUI) && body.u8(3) == ASTM_WIFI_OUI_TYPE

    fun hasDjiDroneIdElement(elements: List<InformationElement>): Boolean = elements.any {
        it.id == VENDOR_SPECIFIC_IE && it.body.size > 3 && it.body.copyOfRange(0, 3).contentEquals(DJI_DRONE_ID_OUI)
    }

    fun buildVendorElement(counter: Int, pack: ByteArray): ByteArray {
        val body = ASTM_WIFI_OUI + byteArrayOf(ASTM_WIFI_OUI_TYPE.toByte(), (counter and 0xFF).toByte()) + pack
        return byteArrayOf(VENDOR_SPECIFIC_IE.toByte(), body.size.toByte()) + body
    }

    fun formatMac(raw: ByteArray): String = raw.joinToString(":") { "%02x".format(it.toInt() and 0xFF) }

    fun decodeWifiFrame(frame: ByteArray): RemoteIdFrame? {
        if (frame.size < MAC_HEADER_SIZE) return null
        val source = formatMac(frame.copyOfRange(10, 16))
        return when (frame.u8(0)) {
            BEACON_FRAME_CONTROL -> decodeInformationElements(
                parseInformationElements(frame.copyOfRange(MAC_HEADER_SIZE + BEACON_FIXED_SIZE, frame.size)),
                source,
            )
            ACTION_FRAME_CONTROL -> decodeNanAction(frame.copyOfRange(MAC_HEADER_SIZE, frame.size), source)
            else -> null
        }
    }

    fun decodeNanAction(body: ByteArray, mac: String? = null): RemoteIdFrame? {
        if (body.size < 6 || body.u8(0) != PUBLIC_ACTION_CATEGORY || body.u8(1) != VENDOR_SPECIFIC_ACTION) return null
        if (!body.copyOfRange(2, 5).contentEquals(WFA_OUI) || body.u8(5) != NAN_OUI_TYPE) return null
        var offset = 6
        while (offset + 3 <= body.size) {
            val attributeId = body.u8(offset)
            val length = body.u16le(offset + 1)
            val end = offset + 3 + length
            if (end > body.size) return null
            val attribute = body.copyOfRange(offset + 3, end)
            if (attributeId == NAN_SERVICE_DESCRIPTOR_ATTRIBUTE && attribute.size >= 6 &&
                attribute.copyOfRange(0, 6).contentEquals(NAN_SERVICE_ID)
            ) {
                return decodeServiceDescriptor(attribute, mac)
            }
            offset = end
        }
        return null
    }

    private fun decodeServiceDescriptor(attribute: ByteArray, mac: String?): RemoteIdFrame? {
        if (attribute.size < 10 || attribute.u8(8) and NAN_SERVICE_INFO_PRESENT == 0) return null
        val infoLength = attribute.u8(9)
        val info = attribute.copyOfRange(10, minOf(attribute.size, 10 + infoLength))
        return decodeNanServiceInfo(info, mac)
    }

    fun decodeNanServiceInfo(info: ByteArray, mac: String? = null): RemoteIdFrame {
        if (info.size < 1 + MESSAGE_SIZE) throw DecodeError("service info NAN trop court: ${info.size} octets")
        return RemoteIdFrame(Transport.WIFI_NAN, info.u8(0), Astm.decodeMessages(info.copyOfRange(1, info.size)), mac)
    }
}
