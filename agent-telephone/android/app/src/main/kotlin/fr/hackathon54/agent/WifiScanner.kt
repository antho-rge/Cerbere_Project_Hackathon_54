package fr.hackathon54.agent

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.wifi.ScanResult
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import fr.hackathon54.coeur.AccessPointSighting
import fr.hackathon54.coeur.remoteid.InformationElement

class WifiScanner(
    private val context: Context,
    private val periodMs: Long,
    private val isUrgent: () -> Boolean,
    private val onSightings: (List<AccessPointSighting>) -> Unit,
) {
    private val wifiManager = context.applicationContext.getSystemService(WifiManager::class.java)
    private val handler = Handler(Looper.getMainLooper())
    private val lastProcessedTimestamp = mutableMapOf<String, Long>()
    var acceptedScans = 0
        private set
    var refusedScans = 0
        private set
    var resultBatches = 0
        private set

    val isWifiOn: Boolean get() = wifiManager.isWifiEnabled
    val hasInformationElements: Boolean get() = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
    val isScanThrottled: Boolean?
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) runCatching { wifiManager.isScanThrottleEnabled }.getOrNull() else null
    val bands: List<String>
        get() = listOfNotNull(
            "2,4",
            "5".takeIf { wifiManager.is5GHzBandSupported },
            "6".takeIf { Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && wifiManager.is6GHzBandSupported },
        )

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) = deliverResults()
    }

    private val tick = object : Runnable {
        override fun run() {
            requestScan()
            handler.postDelayed(this, if (isUrgent()) minOf(periodMs, URGENT_PERIOD_MS) else periodMs)
        }
    }

    fun start() {
        context.registerReceiver(receiver, IntentFilter(WifiManager.SCAN_RESULTS_AVAILABLE_ACTION))
        handler.post(tick)
    }

    fun stop() {
        handler.removeCallbacks(tick)
        runCatching { context.unregisterReceiver(receiver) }
    }

    @Suppress("DEPRECATION")
    private fun requestScan() {
        if (wifiManager.startScan()) acceptedScans += 1 else refusedScans += 1
    }

    @SuppressLint("MissingPermission")
    private fun deliverResults() {
        resultBatches += 1
        val nowUs = SystemClock.elapsedRealtime() * 1000
        val fresh = wifiManager.scanResults.filter { result ->
            val isRecent = nowUs - result.timestamp <= MAX_RESULT_AGE_US
            val isNew = lastProcessedTimestamp[result.BSSID] != result.timestamp
            isRecent && isNew
        }
        fresh.forEach { lastProcessedTimestamp[it.BSSID] = it.timestamp }
        onSightings(fresh.map(::toSighting))
    }

    @Suppress("DEPRECATION")
    private fun toSighting(result: ScanResult): AccessPointSighting {
        val ssid = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            result.wifiSsid?.toString()?.removeSurrounding("\"")
        } else {
            result.SSID
        }
        return AccessPointSighting(
            bssid = result.BSSID.lowercase(),
            ssid = ssid?.takeIf { it.isNotEmpty() && it != WifiManager.UNKNOWN_SSID },
            rssiDbm = result.level,
            frequencyMhz = result.frequency,
            channelWidthHz = channelWidthHz(result.channelWidth),
            elements = informationElements(result),
            security = securityOf(result.capabilities),
        )
    }

    private fun informationElements(result: ScanResult): List<InformationElement> {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return emptyList()
        return result.informationElements.map { element ->
            val buffer = element.getBytes().duplicate()
            val body = ByteArray(buffer.remaining()).also { buffer.get(it) }
            InformationElement(element.getId(), body)
        }
    }

    private fun securityOf(capabilities: String?): String = when {
        capabilities == null -> "inconnue"
        "SAE" in capabilities -> "WPA3"
        "WPA2" in capabilities || "RSN" in capabilities -> "WPA2"
        "WPA" in capabilities -> "WPA"
        "WEP" in capabilities -> "WEP"
        "OWE" in capabilities -> "ouvert chiffré (OWE)"
        else -> "ouvert"
    }

    private fun channelWidthHz(width: Int): Long = when (width) {
        ScanResult.CHANNEL_WIDTH_40MHZ -> 40_000_000L
        ScanResult.CHANNEL_WIDTH_80MHZ -> 80_000_000L
        ScanResult.CHANNEL_WIDTH_160MHZ, ScanResult.CHANNEL_WIDTH_80MHZ_PLUS_MHZ -> 160_000_000L
        else -> 20_000_000L
    }

    companion object {
        private const val MAX_RESULT_AGE_US = 15_000_000L
        private const val URGENT_PERIOD_MS = 4_000L
    }
}
