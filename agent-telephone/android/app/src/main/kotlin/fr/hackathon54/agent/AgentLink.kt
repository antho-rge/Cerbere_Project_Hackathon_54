package fr.hackathon54.agent

import fr.hackathon54.coeur.JsonObject

interface AgentEndpoint {
    val isConnected: Boolean
    val poseSource: PoseSource
    fun send(message: JsonObject): Boolean
}

data class ServerError(val sequence: Int, val reason: String)

object AgentLink {
    @Volatile
    private var endpoint: AgentEndpoint? = null

    @Volatile
    var lastServerError: ServerError? = null
        private set

    val isRunning: Boolean get() = endpoint != null
    val isConnected: Boolean get() = endpoint?.isConnected == true
    val sharedPose: PoseSource? get() = endpoint?.poseSource
    val serverErrorSequence: Int get() = lastServerError?.sequence ?: 0

    fun attach(agent: AgentEndpoint) {
        endpoint = agent
    }

    fun detach(agent: AgentEndpoint) {
        if (endpoint === agent) endpoint = null
    }

    fun send(message: JsonObject): Boolean = endpoint?.send(message) == true

    fun recordServerError(reason: String) {
        lastServerError = ServerError(serverErrorSequence + 1, reason)
    }

    fun serverErrorAfter(sequence: Int): String? = lastServerError?.takeIf { it.sequence > sequence }?.reason
}
