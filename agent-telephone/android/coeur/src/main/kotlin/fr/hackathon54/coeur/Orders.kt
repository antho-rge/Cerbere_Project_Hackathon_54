package fr.hackathon54.coeur

data class OrderRequest(
    val orderId: String,
    val kind: String,
    val mac: String?,
    val lowHz: Long?,
    val highHz: Long?,
    val durationMs: Long?,
)

data class RadioSighting(
    val mac: String,
    val ssid: String?,
    val rssiDbm: Int,
    val frequencyMhz: Int,
    val isDrone: Boolean,
)

private class RunningOrder(val request: OrderRequest, val startedMs: Long, val durationMs: Long) {
    var sightingCount = 0
    var lastRssiDbm: Int? = null
    var maxRssiDbm: Int? = null
    var lastProgressMs = startedMs
    val strongestByMac = linkedMapOf<String, RadioSighting>()

    val endMs: Long get() = startedMs + durationMs

    fun progressAt(nowMs: Long): Double = ((nowMs - startedMs).toDouble() / durationMs).coerceIn(0.0, 1.0)

    fun wants(sighting: RadioSighting): Boolean = when (request.kind) {
        OrderBook.FOLLOW_MAC -> sighting.mac == request.mac
        OrderBook.WATCH_BAND -> sighting.frequencyMhz * 1_000_000L in (request.lowHz ?: 0L)..(request.highHz ?: Long.MAX_VALUE)
        else -> false
    }

    fun absorb(sighting: RadioSighting) {
        sightingCount += 1
        lastRssiDbm = sighting.rssiDbm
        maxRssiDbm = maxOf(maxRssiDbm ?: sighting.rssiDbm, sighting.rssiDbm)
        val known = strongestByMac[sighting.mac]
        if (known == null || sighting.rssiDbm > known.rssiDbm) strongestByMac[sighting.mac] = sighting
    }

    fun result(): JsonObject = when (request.kind) {
        OrderBook.FOLLOW_MAC -> mapOf(
            "mac" to request.mac,
            "sightings" to sightingCount,
            "lastRssiDbm" to lastRssiDbm,
            "maxRssiDbm" to maxRssiDbm,
        )
        else -> mapOf(
            "accessPoints" to strongestByMac.size,
            "droneAccessPoints" to strongestByMac.values.count { it.isDrone },
            "strongest" to strongestByMac.values
                .sortedByDescending { it.rssiDbm }
                .take(OrderBook.LISTED_ACCESS_POINTS)
                .joinToString(" ; ") { "${it.ssid ?: "(SSID caché)"} ${it.mac} ${it.rssiDbm} dBm ${it.frequencyMhz} MHz" },
        )
    }
}

class OrderBook(private val nodeId: String) {
    private val running = linkedMapOf<String, RunningOrder>()

    val isBusy: Boolean get() = running.isNotEmpty()

    val labels: List<String>
        get() = running.values.map { "${it.request.kind} ${it.request.mac ?: ""}".trim() }

    fun accept(request: OrderRequest, nowMs: Long): List<JsonObject> {
        val refusal = refusalOf(request)
        if (refusal != null) return listOf(Protocol.orderStatus(request.orderId, nodeId, "refused", reason = refusal))
        val durationMs = (request.durationMs ?: DEFAULT_DURATION_MS).coerceIn(MIN_DURATION_MS, MAX_DURATION_MS)
        running[request.orderId] = RunningOrder(request.copy(mac = request.mac?.lowercase()), nowMs, durationMs)
        return listOf(Protocol.orderStatus(request.orderId, nodeId, "running", progress = 0.0))
    }

    fun cancel(orderId: String) {
        running.remove(orderId)
    }

    fun isFollowed(sighting: RadioSighting): Boolean {
        val interested = running.values.filter { it.wants(sighting) }
        interested.forEach { it.absorb(sighting) }
        return interested.any { it.request.kind == FOLLOW_MAC }
    }

    fun tick(nowMs: Long): List<JsonObject> {
        val outgoing = mutableListOf<JsonObject>()
        val finished = running.values.filter { nowMs >= it.endMs }
        for (order in finished) {
            running.remove(order.request.orderId)
            outgoing.add(Protocol.orderStatus(order.request.orderId, nodeId, "done", progress = 1.0, result = order.result()))
        }
        for (order in running.values) {
            if (nowMs - order.lastProgressMs < PROGRESS_PERIOD_MS) continue
            order.lastProgressMs = nowMs
            outgoing.add(Protocol.orderStatus(order.request.orderId, nodeId, "running", progress = order.progressAt(nowMs)))
        }
        return outgoing
    }

    private fun refusalOf(request: OrderRequest): String? = when {
        request.kind !in SUPPORTED -> "un téléphone seul ne sait pas exécuter ${request.kind} (ni accord de fréquence ni capture radio)"
        request.kind == FOLLOW_MAC && request.mac.isNullOrBlank() -> "adresse MAC manquante"
        else -> null
    }

    companion object {
        const val FOLLOW_MAC = "followMac"
        const val WATCH_BAND = "watchBand"
        val SUPPORTED = listOf(WATCH_BAND, FOLLOW_MAC)
        const val DEFAULT_DURATION_MS = 60_000L
        const val MIN_DURATION_MS = 2_000L
        const val MAX_DURATION_MS = 600_000L
        const val PROGRESS_PERIOD_MS = 5_000L
        const val LISTED_ACCESS_POINTS = 5
    }
}
