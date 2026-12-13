package fr.hackathon54.agent

import android.os.Handler
import android.os.SystemClock
import fr.hackathon54.coeur.AveragedFix
import fr.hackathon54.coeur.GpsSample
import fr.hackathon54.coeur.HeadingAverager
import fr.hackathon54.coeur.PositionAverager

data class MeasuredPoint(val fix: AveragedFix?, val headingDeg: Double?)

class CaptureMeasurement(
    private val handler: Handler,
    private val source: () -> PoseSource?,
    private val onProgress: (remainingS: Int, sampleCount: Int) -> Unit,
    private val onDone: (MeasuredPoint) -> Unit,
) {
    private val samples = mutableListOf<GpsSample>()
    private val headings = mutableListOf<Double>()
    private var lastFixNs: Long? = null
    private var startedAtMs = 0L

    var isRunning = false
        private set

    private val poll = object : Runnable {
        override fun run() {
            collect()
            val elapsedMs = SystemClock.elapsedRealtime() - startedAtMs
            if (elapsedMs >= DURATION_MS) {
                finish()
                return
            }
            onProgress(((DURATION_MS - elapsedMs + 999) / 1000).toInt(), samples.size)
            handler.postDelayed(this, POLL_MS)
        }
    }

    fun start() {
        samples.clear()
        headings.clear()
        lastFixNs = source()?.fixElapsedNs
        startedAtMs = SystemClock.elapsedRealtime()
        isRunning = true
        handler.post(poll)
    }

    fun cancel() {
        handler.removeCallbacks(poll)
        isRunning = false
    }

    private fun collect() {
        val pose = source() ?: return
        pose.trueHeadingDeg()?.let(headings::add)
        val fixNs = pose.fixElapsedNs ?: return
        if (fixNs == lastFixNs) return
        lastFixNs = fixNs
        pose.current()?.let { samples.add(GpsSample(it.lat, it.lon, it.altM, it.accM)) }
    }

    private fun finish() {
        isRunning = false
        if (samples.isEmpty()) addFreshCurrentFix()
        onDone(MeasuredPoint(PositionAverager.average(samples), HeadingAverager.average(headings)))
    }

    private fun addFreshCurrentFix() {
        val pose = source() ?: return
        val isFresh = (pose.fixAgeS ?: Long.MAX_VALUE) <= FRESH_FIX_S
        if (!isFresh) return
        pose.current()?.let { samples.add(GpsSample(it.lat, it.lon, it.altM, it.accM)) }
    }

    companion object {
        const val DURATION_MS = 5_000L
        private const val POLL_MS = 200L
        private const val FRESH_FIX_S = 2L
    }
}
