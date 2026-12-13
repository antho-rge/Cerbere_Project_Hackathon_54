package fr.hackathon54.agent

import android.os.Handler
import android.os.Looper
import fr.hackathon54.coeur.Json
import fr.hackathon54.coeur.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.TimeUnit

class ServerLink(
    private val url: String,
    private val onOpen: () -> Unit,
    private val onText: (String) -> Unit,
) {
    private val client = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .connectTimeout(10, TimeUnit.SECONDS)
        .build()
    private val mainHandler = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var isStopped = false

    @Volatile
    var isConnected = false
        private set

    var sentCount = 0
        private set
    var droppedCount = 0
        private set
    var lastError: String? = null
        private set

    fun start() {
        isStopped = false
        connect()
    }

    fun stop() {
        isStopped = true
        mainHandler.removeCallbacksAndMessages(null)
        socket?.close(1000, "arrêt")
        socket = null
        isConnected = false
    }

    fun send(message: JsonObject): Boolean {
        val current = socket
        val isSent = isConnected && current != null && current.send(Json.write(message))
        if (isSent) sentCount += 1 else droppedCount += 1
        return isSent
    }

    private fun connect() {
        if (isStopped) return
        val request = runCatching { Request.Builder().url(url).build() }.getOrElse {
            lastError = "adresse invalide : $url"
            return
        }
        socket = client.newWebSocket(request, listener)
    }

    private fun scheduleReconnect() {
        if (isStopped) return
        mainHandler.removeCallbacksAndMessages(null)
        mainHandler.postDelayed({ connect() }, RECONNECT_DELAY_MS)
    }

    private val listener = object : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            mainHandler.post {
                if (webSocket !== socket) return@post
                isConnected = true
                lastError = null
                onOpen()
            }
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            mainHandler.post { if (webSocket === socket) onText(text) }
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            mainHandler.post { lost(webSocket, "fermé ($code)") }
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            mainHandler.post { lost(webSocket, t.message ?: t.javaClass.simpleName) }
        }
    }

    private fun lost(webSocket: WebSocket, reason: String) {
        if (webSocket !== socket) return
        isConnected = false
        lastError = reason
        scheduleReconnect()
    }

    companion object {
        private const val RECONNECT_DELAY_MS = 2_000L
    }
}
