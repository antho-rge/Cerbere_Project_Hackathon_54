package fr.hackathon54.agent

import android.content.Context
import android.os.Handler
import android.os.Looper
import fr.hackathon54.coeur.BleWindow
import fr.hackathon54.coeur.ClockSync
import fr.hackathon54.coeur.DroneSensor
import fr.hackathon54.coeur.JsonObject
import fr.hackathon54.coeur.OrderRequest
import fr.hackathon54.coeur.Protocol
import fr.hackathon54.coeur.RadioCapabilities
import fr.hackathon54.coeur.ServerAddress
import org.json.JSONObject

class AgentRuntime(context: Context, private val config: AgentConfig, private val address: ServerAddress) : AgentEndpoint {
    private val handler = Handler(Looper.getMainLooper())
    private val sensor = DroneSensor(config.nodeId)
    private val clock = ClockSync()
    private val pose = PoseSource(context)
    override val poseSource: PoseSource get() = pose
    override val isConnected: Boolean get() = link.isConnected
    private val wifi = WifiScanner(context, config.wifiPeriodS * 1000L, { sensor.orders.isBusy }) { sightings ->
        sensor.onWifiScanDone()
        sensor.journalOfScan(sightings, now())?.let(link::send)
        sightings.forEach { sendAll(sensor.onAccessPoint(it, now())) }
    }
    private val ble = BleScanner.forRemoteId(context) { sendAll(sensor.onBle(it, now())) }
    private val bleWindow = BleWindow()
    private val bleJournal = BleScanner.forEverything(context, bleWindow::note)
    private val nan = NanScanner(context) { sendAll(sensor.onNan(it, now())) }
    private val link = ServerLink(address.webSocketUrl, ::onConnected, ::onServerText)
    private var lastServerError: String? = null
    private var lastTask: String? = null
    private var tickCount = 0L

    private val tick = object : Runnable {
        override fun run() {
            tickCount += 1
            pose.current()?.let { link.send(Protocol.pose(config.nodeId, now(), it)) }
            if (tickCount % PING_EVERY_TICKS == 0L) link.send(Protocol.ping(System.currentTimeMillis()))
            sendAll(sensor.orders.tick(now()))
            if (tickCount % BLE_JOURNAL_EVERY_TICKS == 0L) sensor.journalOfBle(bleWindow, now())?.let(link::send)
            AgentStatusBoard.text = statusText()
            handler.postDelayed(this, TICK_MS)
        }
    }

    fun start() {
        AgentStatusBoard.isRunning = true
        pose.start()
        wifi.start()
        ble.start()
        bleJournal.start()
        nan.start()
        link.start()
        handler.post(tick)
        AgentLink.attach(this)
    }

    fun stop() {
        AgentLink.detach(this)
        handler.removeCallbacks(tick)
        link.stop()
        nan.stop()
        bleJournal.stop()
        ble.stop()
        wifi.stop()
        pose.stop()
        AgentStatusBoard.isRunning = false
        AgentStatusBoard.text = "Agent arrêté."
    }

    private fun now(): Long = clock.serverTime(System.currentTimeMillis())

    private fun capabilities() = RadioCapabilities(
        hasWifi = wifi.isWifiOn,
        hasBle = ble.isOn,
        hasBleLongRange = ble.supportsLongRange,
        hasWifiAware = nan.isSupported,
        hasWifiInformationElements = wifi.hasInformationElements,
        isWifiScanThrottled = wifi.isScanThrottled,
        wifiBands = wifi.bands,
    )

    private fun onConnected() {
        link.send(Protocol.hello(config.nodeId, config.name, capabilities(), APP_VERSION, address.token))
        link.send(Protocol.ping(System.currentTimeMillis()))
        pose.current()?.let { link.send(Protocol.pose(config.nodeId, now(), it)) }
    }

    private fun onServerText(text: String) {
        val message = runCatching { JSONObject(text) }.getOrNull() ?: return
        when (message.optString("type")) {
            "pong" -> {
                val sample = clock.onPong(message.getLong("t0"), message.getLong("t1"), message.getLong("t2"), System.currentTimeMillis())
                link.send(Protocol.clock(config.nodeId, sample.offsetMs, sample.delayMs))
            }
            "task" -> {
                val mode = message.optString("mode")
                sensor.onTask(mode, message.optLong("centerHz"), message.optLong("spanHz"), message.optLong("durationMs"), now())
                lastTask = "$mode ${message.optLong("centerHz") / 1_000_000} MHz"
            }
            "order" -> sendAll(sensor.orders.accept(orderOf(message), now()))
            "orderCancel" -> sensor.orders.cancel(message.optString("orderId"))
            "welcome" -> lastServerError = null
            "error" -> onServerError(message.optString("reason"))
        }
    }

    override fun send(message: JsonObject): Boolean = link.send(message)

    private fun onServerError(reason: String) {
        lastServerError = reason
        AgentLink.recordServerError(reason)
    }

    private fun orderOf(message: JSONObject): OrderRequest {
        val params = message.optJSONObject("params") ?: JSONObject()
        fun number(name: String): Long? = if (params.has(name) && !params.isNull(name)) params.optLong(name) else null
        return OrderRequest(
            orderId = message.optString("orderId"),
            kind = message.optString("order"),
            mac = params.optString("mac").takeIf { it.isNotBlank() },
            lowHz = number("lowHz"),
            highHz = number("highHz"),
            durationMs = number("durationMs"),
        )
    }

    private fun sendAll(messages: List<JsonObject>) = messages.forEach(link::send)

    private fun statusText(): String {
        val counters = sensor.counters
        val fix = pose.current()
        return buildString {
            appendLine("Nœud ${config.nodeId} « ${config.name} », classe phone-wifi")
            appendLine(if (link.isConnected) "Serveur : connecté à ${address.webSocketUrl}" else "Serveur : déconnecté (${link.lastError ?: "connexion…"})")
            appendLine("Envoyés ${link.sentCount}, perdus hors connexion ${link.droppedCount}, horloge ${clock.best?.offsetMs?.toLong() ?: "?"} ms")
            appendLine(
                if (fix == null) "Position : en attente du GPS"
                else "Position : %.5f, %.5f ±%s m, cap %s°, âge %s s".format(
                    fix.lat, fix.lon, fix.accM?.toInt() ?: "?", fix.headingDeg?.toInt() ?: "?", pose.fixAgeS ?: "?",
                ),
            )
            appendLine("Wi-Fi : ${if (wifi.isWifiOn) "allumé" else "ÉTEINT"}, bandes ${wifi.bands.joinToString("/")} GHz, scans acceptés ${wifi.acceptedScans}, refusés ${wifi.refusedScans}, lots ${wifi.resultBatches}, période ${config.wifiPeriodS} s")
            if (wifi.isScanThrottled == true) appendLine("Android bride les scans à 4 toutes les 2 minutes : Options pour les développeurs, couper « Limitation de la recherche Wi-Fi »")
            if (sensor.orders.isBusy) appendLine("Ordres en cours : ${sensor.orders.labels.joinToString(", ")}")
            appendLine("Points d'accès vus ${counters.accessPointsSeen}, de drones ${counters.droneAccessPoints}, éléments d'information ${if (wifi.hasInformationElements) "lus" else "illisibles (Android < 11)"}")
            appendLine("BLE : ${if (ble.isOn) "allumé" else "ÉTEINT"}, longue portée ${if (ble.supportsLongRange) "oui" else "non"}, trames Remote ID ${counters.bleFrames}${ble.failure?.let { ", $it" } ?: ""}")
            appendLine("NAN : ${nan.state}, trames ${counters.nanFrames}")
            appendLine("Journal de tout ce qui est entendu : ${counters.journalAccessPoints} points d'accès, ${counters.journalBleEmitters} émetteurs Bluetooth envoyés${bleJournal.failure?.let { " ($it)" } ?: ""}")
            appendLine("Remote ID décodés ${counters.remoteIdFrames}, erreurs ${counters.decodeErrors}")
            if (counters.droneIds.isNotEmpty()) appendLine("Drones : ${counters.droneIds.joinToString(", ")}")
            lastTask?.let { appendLine("Tâche serveur : $it") }
            lastServerError?.let { appendLine("Dernière erreur serveur : $it") }
        }
    }

    companion object {
        const val APP_VERSION = "0.4"
        private const val TICK_MS = 1_000L
        private const val PING_EVERY_TICKS = 10L
        private const val BLE_JOURNAL_EVERY_TICKS = 10L
    }
}
