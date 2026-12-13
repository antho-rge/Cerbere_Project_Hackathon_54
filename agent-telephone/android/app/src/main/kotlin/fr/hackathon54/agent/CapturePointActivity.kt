package fr.hackathon54.agent

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.WindowManager
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import fr.hackathon54.coeur.AntennaPreset
import fr.hackathon54.coeur.AveragedFix
import fr.hackathon54.coeur.CapturePointInput
import fr.hackathon54.coeur.JsonObject
import fr.hackathon54.coeur.Protocol
import fr.hackathon54.coeur.ServerAddress
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class CapturePointActivity : Activity() {
    private lateinit var ui: Sobre
    private val handler = Handler(Looper.getMainLooper())
    private var api: StationsApi? = null
    private var ownPose: PoseSource? = null
    private lateinit var measurement: CaptureMeasurement

    private var stations: List<Station> = emptyList()
    private var antennas: List<AntennaPreset> = AntennaPreset.FALLBACK
    private var selectedStationId: String? = null
    private var selectedAntennaId: String? = AntennaPreset.FALLBACK.first().id
    private var isConfirmingClear = false

    private lateinit var agentStateView: TextView
    private lateinit var stationsList: LinearLayout
    private lateinit var stationsNote: TextView
    private lateinit var antennasList: LinearLayout
    private lateinit var antennasNote: TextView
    private lateinit var nameField: EditText
    private lateinit var gpsView: TextView
    private lateinit var compassBlock: LinearLayout
    private lateinit var headingView: TextView
    private lateinit var headingNote: TextView
    private lateinit var markAction: TextView
    private lateinit var progressView: TextView
    private lateinit var resultView: TextView
    private lateinit var clearAction: TextView
    private lateinit var cancelClearAction: TextView

    private val refresh = object : Runnable {
        override fun run() {
            showAgentState()
            showGps()
            showCompass()
            handler.postDelayed(this, REFRESH_MS)
        }
    }

    private val revertClear = Runnable { setConfirmingClear(false) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        ui = Sobre(this)
        ui.applyWindow(this)
        measurement = CaptureMeasurement(handler, ::poseSource, ::showProgress, ::onMeasured)
        setContentView(buildLayout())
        nameField.setText(defaultPointName())
        api = ServerAddress.parse(AgentSettings(this).load().serverText)?.let(::StationsApi)
        renderAntennas()
        loadStations()
        loadAntennas()
    }

    override fun onResume() {
        super.onResume()
        ensureLocation()
        handler.post(refresh)
    }

    override fun onPause() {
        handler.removeCallbacks(refresh)
        if (measurement.isRunning) {
            measurement.cancel()
            showMarkIdle()
            showAlert("Mesure interrompue : l'écran a été quitté.")
        }
        stopOwnPose()
        super.onPause()
    }

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == LOCATION_REQUEST && hasLocationPermission()) startOwnPoseIfNeeded()
    }

    private fun buildLayout(): View {
        agentStateView = ui.body()
        stationsList = verticalList()
        stationsNote = ui.note()
        antennasList = verticalList()
        antennasNote = ui.note()
        nameField = ui.field("Nom du point")
        gpsView = ui.figures("En attente du GPS…")
        headingView = ui.figures("—", 28f)
        headingNote = ui.note()
        compassBlock = verticalList().apply {
            addView(ui.body("Alignez le haut du téléphone sur l'axe de l'antenne."))
            addView(headingView, spaced(8))
            addView(headingNote, spaced(4))
        }
        markAction = ui.action("Marquer ici") { onMarkTapped() }
        progressView = ui.figures()
        resultView = ui.body()
        clearAction = ui.action("Effacer le point") { onClearTapped() }
        cancelClearAction = ui.action("Annuler") { setConfirmingClear(false) }.apply { visibility = View.GONE }

        val content = verticalList().apply {
            setPadding(ui.dp(16), ui.dp(8), ui.dp(16), ui.dp(32))
            addView(ui.title("POINT DE CAPTURE"))
            addView(agentStateView, spaced(4))
            addView(ui.section("Poste"))
            addView(ui.hairline())
            addView(stationsList)
            addView(stationsNote, spaced(6))
            addView(ui.actionRow(ui.action("Recharger les postes") { loadStations() }))
            addView(ui.section("Antenne branchée"))
            addView(ui.hairline())
            addView(antennasList)
            addView(antennasNote, spaced(6))
            addView(ui.section("Nom du point"))
            addView(nameField)
            addView(ui.section("Position"))
            addView(gpsView)
            addView(compassBlock, spaced(12))
            addView(ui.section("Marquage"))
            addView(ui.actionRow(markAction))
            addView(progressView, spaced(6))
            addView(resultView, spaced(6))
            addView(ui.actionRow(clearAction, cancelClearAction), spaced(16))
        }
        return ScrollView(this).apply {
            isFillViewport = true
            addView(content)
        }
    }

    private fun verticalList() = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

    private fun spaced(topDp: Int) = LinearLayout.LayoutParams(
        LinearLayout.LayoutParams.MATCH_PARENT,
        LinearLayout.LayoutParams.WRAP_CONTENT,
    ).apply { topMargin = ui.dp(topDp) }

    private fun defaultPointName(): String = "Point " + SimpleDateFormat("HH:mm", Locale.FRANCE).format(Date())

    private fun poseSource(): PoseSource? = AgentLink.sharedPose ?: ownPose

    private fun hasLocationPermission(): Boolean =
        checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

    private fun ensureLocation() {
        if (hasLocationPermission()) {
            startOwnPoseIfNeeded()
        } else {
            requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), LOCATION_REQUEST)
        }
    }

    private fun startOwnPoseIfNeeded() {
        if (AgentLink.sharedPose != null || ownPose != null) return
        ownPose = PoseSource(this).also { it.start() }
    }

    private fun stopOwnPose() {
        ownPose?.stop()
        ownPose = null
    }

    private fun loadStations() {
        val client = api ?: return showStationsNote("Adresse du serveur absente : renseignez-la sur l'écran principal.", isAlert = true)
        showStationsNote("Chargement des postes…", isAlert = false)
        client.stations { result ->
            when (result) {
                is Fetched.Success -> applyStations(result.value)
                is Fetched.Failure -> showStationsNote("Postes illisibles : ${result.reason}.", isAlert = true)
            }
        }
    }

    private fun applyStations(loaded: List<Station>) {
        stations = loaded
        if (selectedStationId !in loaded.map { it.nodeId }) selectedStationId = loaded.singleOrNull()?.nodeId
        renderStations()
        showStationsNote(if (loaded.isEmpty()) "Aucun poste radio connu du serveur." else "${loaded.size} poste(s).", isAlert = false)
    }

    private fun showStationsNote(text: String, isAlert: Boolean) {
        stationsNote.text = text
        stationsNote.setTextColor(if (isAlert) Palette.ALERT else Palette.MUTED)
    }

    private fun renderStations() {
        stationsList.removeAllViews()
        stations.forEach { station ->
            stationsList.addView(stationRow(station))
            stationsList.addView(ui.hairline())
        }
    }

    private fun stationRow(station: Station): View = ui.selectableRow().apply {
        val heading = LinearLayout(this@CapturePointActivity).apply {
            orientation = LinearLayout.HORIZONTAL
            addView(ui.body(station.name), LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(onlineLabel(station.isOnline))
        }
        addView(heading)
        addView(ui.figures(receiverText(station), 11f), spaced(4))
        addView(ui.figures(pointText(station.capturePoint), 11f).apply {
            if (station.capturePoint == null) setTextColor(Palette.MUTED)
        }, spaced(2))
        ui.markSelected(this, station.nodeId == selectedStationId)
        setOnClickListener {
            selectedStationId = station.nodeId
            setConfirmingClear(false)
            renderStations()
        }
    }

    private fun onlineLabel(isOnline: Boolean): TextView =
        ui.note(if (isOnline) "EN LIGNE" else "HORS LIGNE").apply {
            letterSpacing = 0.1f
            setTextColor(if (isOnline) Palette.ACCENT else Palette.MUTED)
        }

    private fun receiverText(station: Station): String =
        listOfNotNull(station.nodeId, station.sdr ?: "sans récepteur annoncé", station.agentClass).joinToString(" · ")

    private fun pointText(point: StationPoint?): String {
        point ?: return "Aucun point de capture"
        val accuracy = point.accM?.let { " ±${it.toInt()} m" } ?: ""
        return "« ${point.name} » ${coordinates(point.lat, point.lon)}$accuracy"
    }

    private fun loadAntennas() {
        val client = api ?: return showAntennasNote("Liste intégrée : serveur non renseigné.")
        client.antennas { result ->
            when (result) {
                is Fetched.Success -> applyAntennas(result.value)
                is Fetched.Failure -> showAntennasNote("Liste intégrée : antennes du serveur illisibles (${result.reason}).")
            }
        }
    }

    private fun applyAntennas(loaded: List<AntennaPreset>) {
        if (loaded.isEmpty()) return showAntennasNote("Liste intégrée : le serveur n'a proposé aucune antenne.")
        antennas = loaded
        if (selectedAntennaId !in loaded.map { it.id }) selectedAntennaId = loaded.first().id
        showAntennasNote("")
        renderAntennas()
    }

    private fun showAntennasNote(text: String) {
        antennasNote.text = text
        antennasNote.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun renderAntennas() {
        antennasList.removeAllViews()
        antennas.forEach { preset ->
            antennasList.addView(antennaRow(preset))
            antennasList.addView(ui.hairline())
        }
        showCompass()
    }

    private fun antennaRow(preset: AntennaPreset): View = ui.selectableRow().apply {
        addView(ui.body(preset.label))
        addView(ui.figures(antennaText(preset), 11f), spaced(4))
        ui.markSelected(this, preset.id == selectedAntennaId)
        setOnClickListener {
            selectedAntennaId = preset.id
            renderAntennas()
        }
    }

    private fun antennaText(preset: AntennaPreset): String {
        val antenna = preset.antenna
        val gain = "${figure(antenna.gainDbi)} dBi"
        if (!antenna.isDirective) return "omni · $gain"
        return "directive · $gain · ${figure(antenna.beamwidthDeg)}° · av/ar ${figure(antenna.frontBackDb)} dB"
    }

    private fun selectedStation(): Station? = stations.firstOrNull { it.nodeId == selectedStationId }

    private fun selectedAntenna(): AntennaPreset? = antennas.firstOrNull { it.id == selectedAntennaId }

    private fun showAgentState() {
        val (text, isAlert) = when {
            !AgentLink.isRunning -> "Démarrez l'agent d'abord : l'envoi passe par sa connexion au serveur." to true
            !AgentLink.isConnected -> "Agent démarré, mais pas connecté au serveur." to true
            else -> "Agent connecté au serveur." to false
        }
        agentStateView.text = text
        agentStateView.setTextColor(if (isAlert) Palette.ALERT else Palette.MUTED)
    }

    private fun showGps() {
        val source = poseSource()
        val origin = if (AgentLink.sharedPose != null) "GPS de l'agent" else "GPS de cet écran"
        val pose = source?.current()
        gpsView.text = if (pose == null) {
            "En attente du GPS… ($origin)"
        } else {
            val accuracy = pose.accM?.let { "±%.0f m".format(Locale.ROOT, it) } ?: "±? m"
            "${coordinates(pose.lat, pose.lon)}\n$accuracy   âge ${source.fixAgeS ?: "?"} s   ($origin)"
        }
    }

    private fun showCompass() {
        val isDirective = selectedAntenna()?.antenna?.isDirective == true
        compassBlock.visibility = if (isDirective) View.VISIBLE else View.GONE
        if (!isDirective) return
        val source = poseSource()
        val heading = source?.trueHeadingDeg()
        headingView.text = heading?.let { "CAP %03.0f°".format(Locale.ROOT, it) } ?: "CAP —"
        headingNote.text = when {
            heading == null -> "Boussole indisponible."
            source?.hasFix == true -> "Nord géographique."
            else -> "Nord magnétique, en attente du GPS."
        }
    }

    private fun onMarkTapped() {
        if (measurement.isRunning) return
        val problem = markProblem() ?: return startMeasurement()
        showAlert(problem)
    }

    private fun markProblem(): String? = when {
        !AgentLink.isRunning -> "Démarrez l'agent d'abord."
        !AgentLink.isConnected -> "L'agent n'est pas connecté au serveur."
        selectedStation() == null -> "Choisissez un poste."
        selectedAntenna() == null -> "Choisissez l'antenne branchée."
        nameField.text.isBlank() -> "Donnez un nom au point."
        poseSource() == null -> "Position indisponible : autorisez la localisation."
        else -> null
    }

    private fun startMeasurement() {
        setConfirmingClear(false)
        resultView.text = ""
        markAction.isEnabled = false
        markAction.alpha = 0.4f
        measurement.start()
    }

    private fun showProgress(remainingS: Int, sampleCount: Int) {
        progressView.setTextColor(Palette.INK)
        progressView.text = "Mesure : restez immobile, $remainingS s, $sampleCount point(s) reçu(s)"
    }

    private fun showMarkIdle() {
        markAction.isEnabled = true
        markAction.alpha = 1f
        progressView.text = ""
    }

    private fun onMeasured(measured: MeasuredPoint) {
        showMarkIdle()
        val fix = measured.fix ?: return showAlert("Aucune position GPS reçue pendant 5 s : sortez à découvert et recommencez.")
        val station = selectedStation() ?: return showAlert("Choisissez un poste.")
        val antenna = selectedAntenna() ?: return showAlert("Choisissez l'antenne branchée.")
        val aim = measured.headingDeg.takeIf { antenna.antenna.isDirective }
        progressView.setTextColor(Palette.INK)
        progressView.text = measuredText(fix, aim, antenna.antenna.isDirective)
        val input = CapturePointInput(station.nodeId, nameField.text.toString(), fix, aim, antenna)
        sendAndVerify(Protocol.setCapturePoint(input), station, isExpectingPoint = true)
    }

    private fun measuredText(fix: AveragedFix, aim: Double?, isDirective: Boolean): String = buildString {
        append("Mesuré : ${coordinates(fix.lat, fix.lon)}\n")
        append("±%.1f m sur %d point(s)".format(Locale.ROOT, fix.accM, fix.sampleCount))
        if (fix.rejectedCount > 0) append(", ${fix.rejectedCount} écarté(s) (> 30 m)")
        if (isDirective) append("\n" + (aim?.let { "Axe %03.0f°".format(Locale.ROOT, it) } ?: "Axe inconnu : boussole indisponible"))
    }

    private fun onClearTapped() {
        val station = selectedStation() ?: return showAlert("Choisissez un poste.")
        if (!isConfirmingClear) return setConfirmingClear(true)
        setConfirmingClear(false)
        if (!AgentLink.isRunning) return showAlert("Démarrez l'agent d'abord.")
        sendAndVerify(Protocol.clearCapturePoint(station.nodeId), station, isExpectingPoint = false)
    }

    private fun setConfirmingClear(isConfirming: Boolean) {
        isConfirmingClear = isConfirming
        handler.removeCallbacks(revertClear)
        val stationName = selectedStation()?.name.orEmpty()
        clearAction.text = (if (isConfirming) "Confirmer : effacer $stationName" else "Effacer le point").uppercase()
        cancelClearAction.visibility = if (isConfirming) View.VISIBLE else View.GONE
        if (isConfirming) handler.postDelayed(revertClear, CONFIRM_WINDOW_MS)
    }

    private fun sendAndVerify(message: JsonObject, station: Station, isExpectingPoint: Boolean) {
        val errorMark = AgentLink.serverErrorSequence
        if (!AgentLink.send(message)) return showAlert("Envoi impossible : l'agent n'est pas connecté au serveur.")
        showNote("Envoyé, attente de la réponse du serveur…")
        handler.postDelayed({ verify(station, errorMark, isExpectingPoint) }, VERIFY_DELAY_MS)
    }

    private fun verify(station: Station, errorMark: Int, isExpectingPoint: Boolean) {
        AgentLink.serverErrorAfter(errorMark)?.let { return showAlert("Refusé par le serveur : $it") }
        val client = api ?: return showAlert("Adresse du serveur absente.")
        client.stations { result ->
            when (result) {
                is Fetched.Success -> {
                    applyStations(result.value)
                    reportOutcome(result.value.firstOrNull { it.nodeId == station.nodeId }, station.name, isExpectingPoint)
                }
                is Fetched.Failure -> showAlert("Envoyé, mais relecture impossible : ${result.reason}.")
            }
        }
    }

    private fun reportOutcome(station: Station?, fallbackName: String, isExpectingPoint: Boolean) {
        val name = station?.name ?: fallbackName
        val point = station?.capturePoint
        when {
            isExpectingPoint && point != null -> showSuccess("Point enregistré pour $name\n${pointText(point)}")
            isExpectingPoint -> showAlert("Envoyé, mais le serveur ne montre aucun point pour $name.")
            point == null -> showSuccess("Point effacé pour $name.")
            else -> showAlert("Le serveur montre encore un point pour $name.")
        }
    }

    private fun showSuccess(text: String) {
        resultView.setTextColor(Palette.ACCENT)
        resultView.text = text
    }

    private fun showNote(text: String) {
        resultView.setTextColor(Palette.MUTED)
        resultView.text = text
    }

    private fun showAlert(text: String) {
        resultView.setTextColor(Palette.ALERT)
        resultView.text = text
    }

    private fun coordinates(lat: Double, lon: Double): String = "%.6f, %.6f".format(Locale.ROOT, lat, lon)

    private fun figure(value: Double): String =
        if (value == Math.rint(value)) value.toLong().toString() else "%.1f".format(Locale.ROOT, value)

    companion object {
        private const val LOCATION_REQUEST = 11
        private const val REFRESH_MS = 500L
        private const val VERIFY_DELAY_MS = 2_000L
        private const val CONFIRM_WINDOW_MS = 6_000L
    }
}
