package fr.hackathon54.agent

import android.annotation.SuppressLint
import android.content.Context
import android.hardware.GeomagneticField
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Looper
import android.os.SystemClock
import fr.hackathon54.coeur.Pose
import kotlin.math.asin
import kotlin.math.atan2

class PoseSource(context: Context) : LocationListener, SensorEventListener {
    private val locationManager = context.getSystemService(LocationManager::class.java)
    private val sensorManager = context.getSystemService(SensorManager::class.java)
    private val rotation = FloatArray(9)
    private val orientation = FloatArray(3)
    private var location: Location? = null
    private var magneticHeadingDeg: Double? = null
    private var pitchDeg: Double? = null
    private var rollDeg: Double? = null
    private var headingAccuracyDeg: Double? = null

    val hasFix: Boolean get() = location != null
    val fixAgeS: Long? get() = location?.let { (SystemClock.elapsedRealtimeNanos() - it.elapsedRealtimeNanos) / 1_000_000_000L }
    val fixElapsedNs: Long? get() = location?.elapsedRealtimeNanos

    @SuppressLint("MissingPermission")
    fun start() {
        for (provider in listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)) {
            if (locationManager.allProviders.contains(provider)) {
                locationManager.requestLocationUpdates(provider, 1_000L, 0f, this, Looper.getMainLooper())
            }
        }
        sensorManager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)?.let {
            sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_UI)
        }
    }

    fun stop() {
        locationManager.removeUpdates(this)
        sensorManager.unregisterListener(this)
    }

    fun current(): Pose? {
        val fix = location ?: return null
        return Pose(
            lat = fix.latitude,
            lon = fix.longitude,
            altM = if (fix.hasAltitude()) fix.altitude else null,
            accM = if (fix.hasAccuracy()) fix.accuracy.toDouble() else null,
            headingDeg = trueHeadingDeg(),
            pitchDeg = pitchDeg,
            rollDeg = rollDeg,
            headingAccDeg = headingAccuracyDeg,
        )
    }

    fun trueHeadingDeg(): Double? {
        val magnetic = magneticHeadingDeg ?: return null
        return normalize(magnetic + declinationDeg())
    }

    private fun declinationDeg(): Float {
        val fix = location ?: return 0f
        return GeomagneticField(fix.latitude.toFloat(), fix.longitude.toFloat(), fix.altitude.toFloat(), System.currentTimeMillis()).declination
    }

    override fun onLocationChanged(fix: Location) {
        val previous = location
        val isGps = fix.provider == LocationManager.GPS_PROVIDER
        val previousIsFreshGps = previous != null && previous.provider == LocationManager.GPS_PROVIDER &&
            fix.elapsedRealtimeNanos - previous.elapsedRealtimeNanos < GPS_PRIORITY_NS
        if (isGps || !previousIsFreshGps) location = fix
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (event.sensor.type != Sensor.TYPE_ROTATION_VECTOR) return
        SensorManager.getRotationMatrixFromVector(rotation, event.values)
        SensorManager.getOrientation(rotation, orientation)
        magneticHeadingDeg = Math.toDegrees(atan2(rotation[1].toDouble(), rotation[4].toDouble()))
        pitchDeg = Math.toDegrees(asin(rotation[7].toDouble().coerceIn(-1.0, 1.0)))
        rollDeg = Math.toDegrees(orientation[2].toDouble())
        headingAccuracyDeg = event.values.getOrNull(4)?.takeIf { it >= 0f }?.let { Math.toDegrees(it.toDouble()) }
    }

    override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) = Unit

    @Deprecated("Deprecated in Java")
    override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) = Unit

    override fun onProviderEnabled(provider: String) = Unit

    override fun onProviderDisabled(provider: String) = Unit

    private fun normalize(degrees: Double): Double = ((degrees % 360.0) + 360.0) % 360.0

    companion object {
        private const val GPS_PRIORITY_NS = 5_000_000_000L
    }
}
