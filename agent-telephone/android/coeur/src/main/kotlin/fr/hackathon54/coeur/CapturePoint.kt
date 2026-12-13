package fr.hackathon54.coeur

import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

data class GpsSample(val lat: Double, val lon: Double, val altM: Double? = null, val accM: Double? = null)

data class AveragedFix(val lat: Double, val lon: Double, val altM: Double?, val accM: Double, val sampleCount: Int, val rejectedCount: Int)

object PositionAverager {
    const val MAX_GOOD_ACCURACY_M = 30.0
    const val UNKNOWN_ACCURACY_M = 50.0
    private const val MIN_ACCURACY_M = 0.5

    fun average(samples: List<GpsSample>): AveragedFix? {
        if (samples.isEmpty()) return null
        val kept = keptSamples(samples)
        val weights = kept.map { weightOf(it) }
        val totalWeight = weights.sum()
        return AveragedFix(
            lat = kept.zip(weights).sumOf { (sample, weight) -> sample.lat * weight } / totalWeight,
            lon = kept.zip(weights).sumOf { (sample, weight) -> sample.lon * weight } / totalWeight,
            altM = averageAltitude(kept),
            accM = sqrt(kept.size / totalWeight),
            sampleCount = kept.size,
            rejectedCount = samples.size - kept.size,
        )
    }

    private fun keptSamples(samples: List<GpsSample>): List<GpsSample> {
        val good = samples.filter { effectiveAccuracy(it) <= MAX_GOOD_ACCURACY_M }
        return good.ifEmpty { samples }
    }

    private fun averageAltitude(samples: List<GpsSample>): Double? {
        val withAltitude = samples.filter { it.altM != null }
        if (withAltitude.isEmpty()) return null
        val weights = withAltitude.map { weightOf(it) }
        return withAltitude.zip(weights).sumOf { (sample, weight) -> sample.altM!! * weight } / weights.sum()
    }

    private fun effectiveAccuracy(sample: GpsSample): Double =
        (sample.accM ?: UNKNOWN_ACCURACY_M).coerceAtLeast(MIN_ACCURACY_M)

    private fun weightOf(sample: GpsSample): Double {
        val accuracy = effectiveAccuracy(sample)
        return 1.0 / (accuracy * accuracy)
    }
}

object HeadingAverager {
    fun average(headingsDeg: List<Double>): Double? {
        if (headingsDeg.isEmpty()) return null
        val east = headingsDeg.sumOf { sin(Math.toRadians(it)) }
        val north = headingsDeg.sumOf { cos(Math.toRadians(it)) }
        if (east * east + north * north < 1e-12) return null
        return normalizeDegrees(Math.toDegrees(atan2(east, north)))
    }

    fun normalizeDegrees(degrees: Double): Double = ((degrees % 360.0) + 360.0) % 360.0
}

data class Antenna(val kind: String, val gainDbi: Double, val beamwidthDeg: Double, val frontBackDb: Double) {
    val isDirective: Boolean get() = kind == DIRECTIVE

    companion object {
        const val OMNI = "omni"
        const val DIRECTIVE = "directive"
    }
}

data class AntennaPreset(val id: String, val label: String, val antenna: Antenna) {
    companion object {
        val FALLBACK = listOf(
            AntennaPreset("mars-ma-wo-uwb", "MARS MA-WO-UWB (omni large bande)", Antenna(Antenna.OMNI, 3.0, 360.0, 0.0)),
            AntennaPreset("fouet", "Fouet ou télescopique (omni)", Antenna(Antenna.OMNI, 0.0, 360.0, 0.0)),
            AntennaPreset("yagi", "Yagi", Antenna(Antenna.DIRECTIVE, 9.0, 60.0, 18.0)),
        )
    }
}

data class CapturePointInput(
    val targetNodeId: String,
    val name: String,
    val fix: AveragedFix,
    val aimAzimuthDeg: Double?,
    val antenna: AntennaPreset,
)
