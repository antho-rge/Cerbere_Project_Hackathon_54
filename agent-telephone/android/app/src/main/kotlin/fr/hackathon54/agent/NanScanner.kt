package fr.hackathon54.agent

import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.net.wifi.aware.AttachCallback
import android.net.wifi.aware.DiscoverySessionCallback
import android.net.wifi.aware.PeerHandle
import android.net.wifi.aware.SubscribeConfig
import android.net.wifi.aware.SubscribeDiscoverySession
import android.net.wifi.aware.WifiAwareManager
import android.net.wifi.aware.WifiAwareSession
import android.os.Handler
import android.os.Looper
import fr.hackathon54.coeur.NanSighting
import fr.hackathon54.coeur.remoteid.Transports

class NanScanner(context: Context, private val onSighting: (NanSighting) -> Unit) {
    private val handler = Handler(Looper.getMainLooper())
    private val isFeaturePresent = context.packageManager.hasSystemFeature(PackageManager.FEATURE_WIFI_AWARE)
    private val manager: WifiAwareManager? =
        if (isFeaturePresent) context.getSystemService(WifiAwareManager::class.java) else null
    private var session: WifiAwareSession? = null
    private var discovery: SubscribeDiscoverySession? = null

    var state = if (isFeaturePresent) "Wi-Fi Aware présent" else "Wi-Fi Aware absent sur ce téléphone"
        private set

    val isSupported: Boolean get() = isFeaturePresent

    @SuppressLint("MissingPermission")
    fun start() {
        val aware = manager ?: return
        if (!aware.isAvailable) {
            state = "Wi-Fi Aware indisponible (Wi-Fi ou localisation coupés, ou point d'accès actif)"
            return
        }
        aware.attach(object : AttachCallback() {
            override fun onAttached(attached: WifiAwareSession) {
                session = attached
                subscribe(attached)
            }

            override fun onAttachFailed() {
                state = "Wi-Fi Aware : rattachement refusé"
            }
        }, handler)
    }

    fun stop() {
        discovery?.close()
        session?.close()
        discovery = null
        session = null
    }

    @SuppressLint("MissingPermission")
    private fun subscribe(attached: WifiAwareSession) {
        val config = SubscribeConfig.Builder().setServiceName(Transports.NAN_SERVICE_NAME).build()
        attached.subscribe(config, object : DiscoverySessionCallback() {
            override fun onSubscribeStarted(started: SubscribeDiscoverySession) {
                discovery = started
                state = "Wi-Fi Aware : abonné à ${Transports.NAN_SERVICE_NAME}"
            }

            override fun onSessionConfigFailed() {
                state = "Wi-Fi Aware : abonnement refusé"
            }

            override fun onServiceDiscovered(peerHandle: PeerHandle, serviceSpecificInfo: ByteArray?, matchFilter: MutableList<ByteArray>?) {
                deliver(peerHandle, serviceSpecificInfo)
            }

            override fun onMessageReceived(peerHandle: PeerHandle, message: ByteArray?) {
                deliver(peerHandle, message)
            }
        }, handler)
    }

    private fun deliver(peerHandle: PeerHandle, info: ByteArray?) {
        if (info == null || info.isEmpty()) return
        onSighting(NanSighting(peerHandle.hashCode().toString(), info))
    }
}
