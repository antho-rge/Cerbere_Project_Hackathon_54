package fr.hackathon54.agent

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.view.WindowManager
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.zxing.integration.android.IntentIntegrator
import fr.hackathon54.coeur.ServerAddress

class MainActivity : Activity() {
    private lateinit var settings: AgentSettings
    private lateinit var serverField: EditText
    private lateinit var nameField: EditText
    private lateinit var periodField: EditText
    private lateinit var statusView: TextView
    private lateinit var mapView: WebView
    private val handler = Handler(Looper.getMainLooper())
    private var loadedMapUrl: String? = null

    private val refresh = object : Runnable {
        override fun run() {
            statusView.text = AgentStatusBoard.text
            handler.postDelayed(this, 1_000L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        settings = AgentSettings(this)
        setContentView(buildLayout())
        val config = settings.load()
        serverField.setText(config.serverText)
        nameField.setText(config.name)
        periodField.setText(config.wifiPeriodS.toString())
        showMap(config.serverText)
        handleLaunchIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLaunchIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        handler.post(refresh)
    }

    override fun onPause() {
        handler.removeCallbacks(refresh)
        super.onPause()
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val scanned = IntentIntegrator.parseActivityResult(requestCode, resultCode, data)
        if (scanned == null) {
            super.onActivityResult(requestCode, resultCode, data)
            return
        }
        scanned.contents?.let {
            serverField.setText(it)
            startAgent()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != PERMISSIONS_REQUEST) return
        val refused = permissions.filterIndexed { index, _ -> grantResults.getOrNull(index) != PackageManager.PERMISSION_GRANTED }
        if (refused.isEmpty()) {
            AgentService.start(this)
        } else {
            AgentStatusBoard.text = "Permissions refusées : ${refused.joinToString { it.substringAfterLast('.') }}.\n" +
                "Ouvrez Réglages > Applications > Agent drone > Autorisations, puis réessayez."
        }
    }

    private fun handleLaunchIntent(intent: Intent?) {
        val link = intent?.data ?: return
        val server = link.getQueryParameter("serveur") ?: return
        serverField.setText(server)
        link.getQueryParameter("nom")?.takeIf { it.isNotBlank() }?.let(nameField::setText)
        startAgent()
    }

    private fun buildLayout(): View {
        val ui = Sobre(this)
        ui.applyWindow(this)
        serverField = ui.field("Adresse du serveur, avec son jeton (https://…/?jeton=…)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        nameField = ui.field("Nom de l'agent")
        periodField = ui.field("Période scan Wi-Fi (s)", InputType.TYPE_CLASS_NUMBER)
        statusView = ui.figures(AgentStatusBoard.text, 11f)
        mapView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = WebViewClient()
        }
        val fields = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(ui.dp(16), 0, ui.dp(16), ui.dp(12))
            addView(ui.title("AGENT DRONE"))
            addView(serverField)
            addView(nameField)
            addView(periodField)
            addView(ui.actionRow(
                ui.action("Scanner QR") { scanQr() },
                ui.action("Démarrer") { startAgent() },
                ui.action("Arrêter") { AgentService.stop(this@MainActivity) },
            ), spacedBy(ui, 8))
            addView(ui.actionRow(
                ui.action("Options dév.") { openDeveloperOptions() },
                ui.action("Batterie") { askBatteryExemption() },
                ui.action("Carte") { showMap(serverField.text.toString(), force = true) },
            ))
            addView(ui.actionRow(ui.action("Point de capture") { openCapturePoint() }))
            addView(statusView, spacedBy(ui, 16))
        }
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(ScrollView(this@MainActivity).apply { addView(fields) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
            addView(ui.hairline())
            addView(mapView, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1.2f))
        }
    }

    private fun spacedBy(ui: Sobre, topDp: Int) = LinearLayout.LayoutParams(
        LinearLayout.LayoutParams.MATCH_PARENT,
        LinearLayout.LayoutParams.WRAP_CONTENT,
    ).apply { topMargin = ui.dp(topDp) }

    private fun openCapturePoint() {
        saveFields()
        startActivity(Intent(this, CapturePointActivity::class.java))
    }

    private fun saveFields(): AgentConfig {
        val current = settings.load()
        val period = periodField.text.toString().toIntOrNull()?.coerceAtLeast(AgentSettings.MIN_WIFI_PERIOD_S)
            ?: AgentSettings.DEFAULT_WIFI_PERIOD_S
        val updated = current.copy(
            serverText = serverField.text.toString().trim(),
            name = nameField.text.toString().trim().ifEmpty { current.name },
            wifiPeriodS = period,
        )
        settings.save(updated)
        return updated
    }

    private fun startAgent() {
        val config = saveFields()
        if (ServerAddress.parse(config.serverText) == null) {
            AgentStatusBoard.text = "Saisissez ou scannez l'adresse du serveur."
            return
        }
        showMap(config.serverText)
        val missing = requiredPermissions().filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) AgentService.start(this) else requestPermissions(missing.toTypedArray(), PERMISSIONS_REQUEST)
    }

    private fun requiredPermissions(): List<String> = buildList {
        add(Manifest.permission.ACCESS_FINE_LOCATION)
        add(Manifest.permission.ACCESS_COARSE_LOCATION)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) add(Manifest.permission.BLUETOOTH_SCAN)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            add(Manifest.permission.NEARBY_WIFI_DEVICES)
            add(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun showMap(serverText: String, force: Boolean = false) {
        val url = ServerAddress.parse(serverText)?.mapUrl ?: return
        if (url == loadedMapUrl && !force) return
        loadedMapUrl = url
        mapView.loadUrl(url)
    }

    private fun scanQr() {
        IntentIntegrator(this)
            .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
            .setPrompt("Visez le QR code affiché par le serveur")
            .setOrientationLocked(false)
            .setBeepEnabled(false)
            .initiateScan()
    }

    private fun openDeveloperOptions() {
        runCatching { startActivity(Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)) }
            .onFailure { AgentStatusBoard.text = "Options pour les développeurs non activées : touchez 7 fois « Numéro de build »." }
    }

    @SuppressLint("BatteryLife")
    private fun askBatteryExemption() {
        val power = getSystemService(PowerManager::class.java)
        if (power.isIgnoringBatteryOptimizations(packageName)) {
            AgentStatusBoard.text = "Optimisation de batterie déjà désactivée pour l'agent."
            return
        }
        startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
    }

    companion object {
        private const val PERMISSIONS_REQUEST = 7
    }
}
