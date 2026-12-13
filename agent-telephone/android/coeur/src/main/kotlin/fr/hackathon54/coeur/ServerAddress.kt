package fr.hackathon54.coeur

import java.net.URI

data class ServerAddress(val webSocketUrl: String, val mapUrl: String, val origin: String, val token: String? = null) {
    companion object {
        private const val DEFAULT_PORT = 8780
        private const val TOKEN_PARAMETER = "jeton"

        fun parse(text: String): ServerAddress? {
            val trimmed = text.trim()
            if (trimmed.isEmpty()) return null
            val withScheme = if ("://" in trimmed) trimmed else "http://$trimmed"
            val uri = runCatching { URI(withScheme) }.getOrNull() ?: return null
            val host = uri.host ?: return null
            val isSecure = uri.scheme == "https" || uri.scheme == "wss"
            val port = when {
                uri.port > 0 -> uri.port
                "://" !in trimmed && !trimmed.substringBefore('/').contains(':') -> DEFAULT_PORT
                else -> -1
            }
            val authority = if (port > 0) "$host:$port" else host
            val httpScheme = if (isSecure) "https" else "http"
            val wsScheme = if (isSecure) "wss" else "ws"
            val origin = "$httpScheme://$authority"
            val token = tokenOf(uri.rawQuery)
            return ServerAddress(
                webSocketUrl = "$wsScheme://$authority/ws",
                mapUrl = "$origin/?agent=ecran&vue=commandement&sw=0" + (token?.let { "&$TOKEN_PARAMETER=$it" } ?: ""),
                origin = origin,
                token = token,
            )
        }

        private fun tokenOf(rawQuery: String?): String? = rawQuery
            ?.split('&')
            ?.map { it.split('=', limit = 2) }
            ?.firstOrNull { it.size == 2 && it[0] == TOKEN_PARAMETER && it[1].isNotEmpty() }
            ?.get(1)
    }
}
