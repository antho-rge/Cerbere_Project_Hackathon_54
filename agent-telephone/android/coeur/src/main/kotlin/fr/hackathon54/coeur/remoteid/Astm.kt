package fr.hackathon54.coeur.remoteid

const val MESSAGE_SIZE = 25
private const val PACK_HEADER_SIZE = 3
private const val PACK_MAX_MESSAGES = 9
private const val LATLON_SCALE = 1e-7
private const val ALTITUDE_STEP_M = 0.5
private const val ALTITUDE_OFFSET_M = 1000.0
private const val SPEED_SLOW_STEP = 0.25
private const val SPEED_FAST_STEP = 0.75
private const val SPEED_SLOW_MAX_RAW = 255
private const val VERTICAL_SPEED_STEP = 0.5
private const val INVALID_SPEED_HORIZONTAL_RAW = 255
private const val INVALID_SPEED_VERTICAL_RAW = 126
private const val INVALID_DIRECTION_DEG = 361
private const val INVALID_TIMESTAMP_RAW = 0xFFFF
private const val AREA_RADIUS_STEP_M = 10
const val EPOCH_2019_UNIX_S = 1546300800L

object MessageType {
    const val BASIC_ID = 0
    const val LOCATION = 1
    const val AUTH = 2
    const val SELF_ID = 3
    const val SYSTEM = 4
    const val OPERATOR_ID = 5
    const val PACK = 0xF
}

object IdType {
    const val NONE = 0
    const val SERIAL_NUMBER = 1
    const val CAA_REGISTRATION = 2
    const val UTM_UUID = 3
    const val SPECIFIC_SESSION = 4
}

object OperatorLocationType {
    const val TAKEOFF = 0
    const val LIVE_GNSS = 1
    const val FIXED = 2
}

class DecodeError(message: String) : IllegalArgumentException(message)

sealed interface RemoteIdMessage

data class BasicId(val idType: Int, val uaType: Int, val uasId: String) : RemoteIdMessage

data class Location(
    val status: Int,
    val directionDeg: Double?,
    val speedHorizontalMs: Double?,
    val speedVerticalMs: Double?,
    val latitude: Double?,
    val longitude: Double?,
    val altitudeBaroM: Double?,
    val altitudeGeoM: Double?,
    val heightM: Double?,
    val isHeightOverGround: Boolean,
    val timestampS: Double?,
) : RemoteIdMessage

data class SelfId(val descriptionType: Int, val description: String) : RemoteIdMessage

data class SystemMessage(
    val operatorLocationType: Int,
    val classificationType: Int,
    val operatorLatitude: Double?,
    val operatorLongitude: Double?,
    val areaCount: Int,
    val areaRadiusM: Int,
    val categoryEu: Int,
    val classEu: Int,
    val operatorAltitudeGeoM: Double?,
    val timestampUnixS: Long,
) : RemoteIdMessage

data class OperatorId(val operatorIdType: Int, val operatorId: String) : RemoteIdMessage

data class Auth(val authType: Int, val page: Int) : RemoteIdMessage

class RemoteIdRecord {
    val basicIds = mutableListOf<BasicId>()
    var location: Location? = null
        private set
    var selfId: SelfId? = null
        private set
    var system: SystemMessage? = null
        private set
    var operatorId: OperatorId? = null
        private set

    fun absorb(message: RemoteIdMessage) {
        when (message) {
            is BasicId -> if (message !in basicIds) basicIds.add(message)
            is Location -> location = message
            is SelfId -> selfId = message
            is SystemMessage -> system = message
            is OperatorId -> operatorId = message
            is Auth -> Unit
        }
    }

    fun absorbAll(messages: List<RemoteIdMessage>) = messages.forEach(::absorb)

    val primaryId: String?
        get() = basicIds.firstOrNull { it.idType == IdType.SERIAL_NUMBER }?.uasId ?: basicIds.firstOrNull()?.uasId
}

object Astm {
    fun decodeMessages(data: ByteArray): List<RemoteIdMessage> {
        if (data.size < MESSAGE_SIZE) throw DecodeError("message trop court: ${data.size} octets")
        if (typeOf(data[0]) == MessageType.PACK) return decodePack(data)
        return listOf(decodeSingle(data.copyOfRange(0, MESSAGE_SIZE)))
    }

    fun decodePack(data: ByteArray): List<RemoteIdMessage> {
        val singleSize = data.u8(1)
        val count = data.u8(2)
        if (singleSize != MESSAGE_SIZE) throw DecodeError("taille de message annoncée invalide: $singleSize")
        if (count > PACK_MAX_MESSAGES) throw DecodeError("pack trop grand: $count")
        val end = PACK_HEADER_SIZE + count * MESSAGE_SIZE
        if (data.size < end) throw DecodeError("pack tronqué")
        return (PACK_HEADER_SIZE until end step MESSAGE_SIZE).map { start ->
            decodeSingle(data.copyOfRange(start, start + MESSAGE_SIZE))
        }
    }

    fun decodeSingle(message: ByteArray): RemoteIdMessage {
        if (message.size < MESSAGE_SIZE) throw DecodeError("message trop court: ${message.size} octets")
        return when (val kind = typeOf(message[0])) {
            MessageType.BASIC_ID -> decodeBasicId(message)
            MessageType.LOCATION -> decodeLocation(message)
            MessageType.AUTH -> Auth(authType = message.u8(1) shr 4, page = message.u8(1) and 0x0F)
            MessageType.SELF_ID -> SelfId(message.u8(1), asciiField(message, 2, 25))
            MessageType.SYSTEM -> decodeSystem(message)
            MessageType.OPERATOR_ID -> OperatorId(message.u8(1), asciiField(message, 2, 22))
            else -> throw DecodeError("type de message inconnu: $kind")
        }
    }

    private fun typeOf(header: Byte): Int = (header.toInt() and 0xFF) shr 4

    private fun decodeBasicId(message: ByteArray) = BasicId(
        idType = message.u8(1) shr 4,
        uaType = message.u8(1) and 0x0F,
        uasId = asciiField(message, 2, 22),
    )

    private fun decodeLocation(message: ByteArray): Location {
        val flags = message.u8(1)
        val isFastSpeed = flags and 0x01 != 0
        val isWestHalf = flags and 0x02 != 0
        val verticalRaw = message[4].toInt()
        val timestampRaw = message.u16le(21)
        return Location(
            status = flags shr 4,
            directionDeg = decodeDirection(message.u8(2), isWestHalf),
            speedHorizontalMs = decodeHorizontalSpeed(message.u8(3), isFastSpeed),
            speedVerticalMs = if (verticalRaw == INVALID_SPEED_VERTICAL_RAW) null else verticalRaw * VERTICAL_SPEED_STEP,
            latitude = decodeLatLon(message.s32le(5)),
            longitude = decodeLatLon(message.s32le(9)),
            altitudeBaroM = decodeAltitude(message.u16le(13)),
            altitudeGeoM = decodeAltitude(message.u16le(15)),
            heightM = decodeAltitude(message.u16le(17)),
            isHeightOverGround = flags and 0x04 != 0,
            timestampS = if (timestampRaw == INVALID_TIMESTAMP_RAW) null else timestampRaw / 10.0,
        )
    }

    private fun decodeSystem(message: ByteArray): SystemMessage {
        val flags = message.u8(1)
        val classByte = message.u8(17)
        return SystemMessage(
            operatorLocationType = flags and 0x03,
            classificationType = (flags shr 2) and 0x07,
            operatorLatitude = decodeLatLon(message.s32le(2)),
            operatorLongitude = decodeLatLon(message.s32le(6)),
            areaCount = message.u16le(10),
            areaRadiusM = message.u8(12) * AREA_RADIUS_STEP_M,
            categoryEu = classByte shr 4,
            classEu = classByte and 0x0F,
            operatorAltitudeGeoM = decodeAltitude(message.u16le(18)),
            timestampUnixS = EPOCH_2019_UNIX_S + message.u32le(20),
        )
    }

    private fun decodeDirection(raw: Int, isWestHalf: Boolean): Double? {
        val degrees = if (isWestHalf) raw + 180 else raw
        return if (degrees >= INVALID_DIRECTION_DEG) null else degrees.toDouble()
    }

    private fun decodeHorizontalSpeed(raw: Int, isFast: Boolean): Double? = when {
        raw == INVALID_SPEED_HORIZONTAL_RAW && isFast -> null
        isFast -> raw * SPEED_FAST_STEP + SPEED_SLOW_MAX_RAW * SPEED_SLOW_STEP
        else -> raw * SPEED_SLOW_STEP
    }

    private fun decodeLatLon(raw: Int): Double? = if (raw == 0) null else raw * LATLON_SCALE

    private fun decodeAltitude(raw: Int): Double? = if (raw == 0) null else raw * ALTITUDE_STEP_M - ALTITUDE_OFFSET_M

    private fun asciiField(message: ByteArray, from: Int, until: Int): String {
        val raw = message.copyOfRange(from, until)
        val end = raw.indexOf(0.toByte()).let { if (it < 0) raw.size else it }
        return raw.copyOfRange(0, end).map { byte -> if (byte in 0..127) byte.toInt().toChar() else '�' }
            .joinToString("").trim()
    }
}

fun ByteArray.u8(index: Int): Int = this[index].toInt() and 0xFF

fun ByteArray.u16le(index: Int): Int = u8(index) or (u8(index + 1) shl 8)

fun ByteArray.s32le(index: Int): Int = u8(index) or (u8(index + 1) shl 8) or (u8(index + 2) shl 16) or (u8(index + 3) shl 24)

fun ByteArray.u32le(index: Int): Long = s32le(index).toLong() and 0xFFFFFFFFL
