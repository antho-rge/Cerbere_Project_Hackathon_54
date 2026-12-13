package fr.hackathon54.coeur.remoteid

data class FrenchBeacon(
    val frenchId: String?,
    val ansiId: String?,
    val latitude: Double?,
    val longitude: Double?,
    val altitudeM: Int?,
    val heightM: Int?,
    val takeoffLatitude: Double?,
    val takeoffLongitude: Double?,
    val speedMs: Int?,
    val headingDeg: Int?,
) {
    val primaryId: String? get() = ansiId?.takeIf { it.isNotBlank() } ?: frenchId?.takeIf { it.isNotBlank() }
}

object FrenchBeaconDecoder {
    private val OUI = byteArrayOf(0x6A, 0x5C, 0x35)
    private const val VENDOR_TYPE = 0x01
    private const val COORDINATE_SCALE = 1e-5

    object Tag {
        const val VERSION = 1
        const val FRENCH_ID = 2
        const val ANSI_ID = 3
        const val LATITUDE = 4
        const val LONGITUDE = 5
        const val ALTITUDE = 6
        const val HEIGHT = 7
        const val TAKEOFF_LATITUDE = 8
        const val TAKEOFF_LONGITUDE = 9
        const val SPEED = 10
        const val HEADING = 11
    }

    fun isFrenchVendorElement(body: ByteArray): Boolean =
        body.size > 4 && body.copyOfRange(0, 3).contentEquals(OUI) && body.u8(3) == VENDOR_TYPE

    fun decode(elements: List<InformationElement>): FrenchBeacon? =
        elements.firstOrNull { it.id == Transports.VENDOR_SPECIFIC_IE && isFrenchVendorElement(it.body) }
            ?.let { decodeBody(it.body) }

    fun decodeBody(body: ByteArray): FrenchBeacon {
        val fields = mutableMapOf<Int, ByteArray>()
        var offset = 4
        while (offset + 2 <= body.size) {
            val tag = body.u8(offset)
            val end = offset + 2 + body.u8(offset + 1)
            if (end > body.size) break
            fields[tag] = body.copyOfRange(offset + 2, end)
            offset = end
        }
        return FrenchBeacon(
            frenchId = fields[Tag.FRENCH_ID]?.let(::ascii),
            ansiId = fields[Tag.ANSI_ID]?.let(::ascii),
            latitude = fields[Tag.LATITUDE]?.let { signedBigEndian(it) * COORDINATE_SCALE },
            longitude = fields[Tag.LONGITUDE]?.let { signedBigEndian(it) * COORDINATE_SCALE },
            altitudeM = fields[Tag.ALTITUDE]?.let(::signedBigEndian),
            heightM = fields[Tag.HEIGHT]?.let(::signedBigEndian),
            takeoffLatitude = fields[Tag.TAKEOFF_LATITUDE]?.let { signedBigEndian(it) * COORDINATE_SCALE },
            takeoffLongitude = fields[Tag.TAKEOFF_LONGITUDE]?.let { signedBigEndian(it) * COORDINATE_SCALE },
            speedMs = fields[Tag.SPEED]?.let { it.u8(0) },
            headingDeg = fields[Tag.HEADING]?.let(::unsignedBigEndian),
        )
    }

    fun encodeBody(fields: List<Pair<Int, ByteArray>>): ByteArray =
        fields.fold(OUI + byteArrayOf(VENDOR_TYPE.toByte())) { body, (tag, value) ->
            body + byteArrayOf(tag.toByte(), value.size.toByte()) + value
        }

    fun bigEndian(value: Int, size: Int): ByteArray = ByteArray(size) { index -> (value shr (8 * (size - 1 - index))).toByte() }

    private fun signedBigEndian(raw: ByteArray): Int {
        val unsigned = unsignedBigEndian(raw)
        val bits = raw.size * 8
        return if (bits < 32 && unsigned >= 1 shl (bits - 1)) unsigned - (1 shl bits) else unsigned
    }

    private fun unsignedBigEndian(raw: ByteArray): Int = raw.fold(0) { value, byte -> (value shl 8) or (byte.toInt() and 0xFF) }

    private fun ascii(raw: ByteArray): String =
        raw.takeWhile { it != 0.toByte() }.map { if (it in 32..126) it.toInt().toChar() else ' ' }.joinToString("").trim()
}
