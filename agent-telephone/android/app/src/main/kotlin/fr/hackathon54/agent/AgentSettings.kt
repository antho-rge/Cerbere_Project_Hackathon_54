package fr.hackathon54.agent

import android.content.Context
import java.util.UUID

data class AgentConfig(val serverText: String, val name: String, val nodeId: String, val wifiPeriodS: Int)

class AgentSettings(context: Context) {
    private val preferences = context.applicationContext.getSharedPreferences("agent", Context.MODE_PRIVATE)

    fun load(): AgentConfig = AgentConfig(
        serverText = preferences.getString(KEY_SERVER, "") ?: "",
        name = preferences.getString(KEY_NAME, null) ?: "Téléphone",
        nodeId = preferences.getString(KEY_NODE, null) ?: newNodeId().also { preferences.edit().putString(KEY_NODE, it).apply() },
        wifiPeriodS = preferences.getInt(KEY_WIFI_PERIOD, DEFAULT_WIFI_PERIOD_S),
    )

    fun save(config: AgentConfig) {
        preferences.edit()
            .putString(KEY_SERVER, config.serverText)
            .putString(KEY_NAME, config.name)
            .putString(KEY_NODE, config.nodeId)
            .putInt(KEY_WIFI_PERIOD, config.wifiPeriodS)
            .apply()
    }

    private fun newNodeId(): String = "t-" + UUID.randomUUID().toString().take(4)

    companion object {
        const val DEFAULT_WIFI_PERIOD_S = 30
        const val MIN_WIFI_PERIOD_S = 2
        private const val KEY_SERVER = "server"
        private const val KEY_NAME = "name"
        private const val KEY_NODE = "nodeId"
        private const val KEY_WIFI_PERIOD = "wifiPeriodS"
    }
}

object AgentStatusBoard {
    @Volatile
    var isRunning = false

    @Volatile
    var text = "Agent arrêté."
}
