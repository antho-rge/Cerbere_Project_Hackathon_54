package fr.hackathon54.agent

import android.os.Handler
import android.os.Looper
import fr.hackathon54.coeur.Antenna
import fr.hackathon54.coeur.AntennaPreset
import fr.hackathon54.coeur.ServerAddress
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

data class StationPoint(val name: String, val lat: Double, val lon: Double, val accM: Double?, val antennaLabel: String?, val markedT: Long?)

data class Station(
    val nodeId: String,
    val name: String,
    val agentClass: String?,
    val sdr: String?,
    val isOnline: Boolean,
    val capturePoint: StationPoint?,
)

sealed interface Fetched<out T> {
    data class Success<T>(val value: T) : Fetched<T>
    data class Failure(val reason: String) : Fetched<Nothing>
}

class StationsApi(private val address: ServerAddress) {
    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .build()
    private val mainHandler = Handler(Looper.getMainLooper())

    fun stations(onDone: (Fetched<List<Station>>) -> Unit) = get("/api/stations", onDone) { body ->
        JSONArray(body).objects().map(::stationOf)
    }

    fun antennas(onDone: (Fetched<List<AntennaPreset>>) -> Unit) = get("/api/antennes", onDone) { body ->
        JSONArray(body).objects().map(::antennaPresetOf)
    }

    private fun <T> get(path: String, onDone: (Fetched<T>) -> Unit, parse: (String) -> T) {
        val request = Request.Builder().url(address.origin + path).apply {
            address.token?.let { header(TOKEN_HEADER, it) }
        }.build()
        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                deliver(onDone, Fetched.Failure(e.message ?: e.javaClass.simpleName))
            }

            override fun onResponse(call: Call, response: Response) {
                val result = response.use { readResult(it, parse) }
                deliver(onDone, result)
            }
        })
    }

    private fun <T> readResult(response: Response, parse: (String) -> T): Fetched<T> = when {
        response.code == 401 -> Fetched.Failure("jeton refusé (401)")
        !response.isSuccessful -> Fetched.Failure("réponse HTTP ${response.code}")
        else -> runCatching { Fetched.Success(parse(response.body?.string().orEmpty())) }
            .getOrElse { Fetched.Failure("réponse illisible") }
    }

    private fun <T> deliver(onDone: (Fetched<T>) -> Unit, result: Fetched<T>) {
        mainHandler.post { onDone(result) }
    }

    private fun stationOf(json: JSONObject) = Station(
        nodeId = json.getString("nodeId"),
        name = json.optString("name").ifBlank { json.getString("nodeId") },
        agentClass = json.optStringOrNull("agentClass"),
        sdr = json.optStringOrNull("sdr"),
        isOnline = json.optBoolean("isOnline"),
        capturePoint = json.optJSONObject("capturePoint")?.let(::pointOf),
    )

    private fun pointOf(json: JSONObject) = StationPoint(
        name = json.optString("name"),
        lat = json.getDouble("lat"),
        lon = json.getDouble("lon"),
        accM = json.optDoubleOrNull("accM"),
        antennaLabel = json.optStringOrNull("antennaLabel"),
        markedT = if (json.has("markedT") && !json.isNull("markedT")) json.optLong("markedT") else null,
    )

    private fun antennaPresetOf(json: JSONObject): AntennaPreset {
        val antenna = json.getJSONObject("antenna")
        return AntennaPreset(
            id = json.optString("id"),
            label = json.getString("label"),
            antenna = Antenna(
                kind = antenna.getString("kind"),
                gainDbi = antenna.optDouble("gainDbi", 0.0),
                beamwidthDeg = antenna.optDouble("beamwidthDeg", 360.0),
                frontBackDb = antenna.optDouble("frontBackDb", 0.0),
            ),
        )
    }

    private fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }

    private fun JSONObject.optStringOrNull(name: String): String? =
        if (has(name) && !isNull(name)) optString(name).takeIf { it.isNotBlank() } else null

    private fun JSONObject.optDoubleOrNull(name: String): Double? =
        if (has(name) && !isNull(name)) optDouble(name).takeIf { it.isFinite() } else null

    companion object {
        private const val TOKEN_HEADER = "x-jeton"
    }
}
