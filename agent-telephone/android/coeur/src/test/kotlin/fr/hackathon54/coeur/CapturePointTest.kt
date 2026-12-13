package fr.hackathon54.coeur

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CapturePointTest {
    private val yagi = AntennaPreset.FALLBACK.first { it.id == "yagi" }
    private val mars = AntennaPreset.FALLBACK.first { it.id == "mars-ma-wo-uwb" }
    private val fix = AveragedFix(48.810193456, 7.838264321, 162.04, 3.21, 5, 0)

    @Test
    fun averageWeightsByInverseSquaredAccuracy() {
        val fix = PositionAverager.average(listOf(GpsSample(48.0, 7.0, accM = 2.0), GpsSample(48.0003, 7.0003, accM = 4.0)))!!
        assertEquals(48.00006, fix.lat, 1e-9)
        assertEquals(7.00006, fix.lon, 1e-9)
        assertEquals(2, fix.sampleCount)
    }

    @Test
    fun averageRejectsPoorFixesWhenBetterOnesRemain() {
        val fix = PositionAverager.average(listOf(
            GpsSample(48.0, 7.0, accM = 5.0),
            GpsSample(48.0, 7.0, accM = 5.0),
            GpsSample(49.0, 8.0, accM = 31.0),
            GpsSample(49.0, 8.0),
        ))!!
        assertEquals(48.0, fix.lat, 1e-12)
        assertEquals(2, fix.sampleCount)
        assertEquals(2, fix.rejectedCount)
        assertEquals(5.0, fix.accM, 1e-9)
    }

    @Test
    fun averageKeepsPoorFixesWhenNothingBetterExists() {
        val fix = PositionAverager.average(listOf(GpsSample(48.0, 7.0, 100.0, 40.0), GpsSample(48.001, 7.0, null, 40.0)))!!
        assertEquals(48.0005, fix.lat, 1e-9)
        assertEquals(100.0, fix.altM!!, 1e-9)
        assertEquals(40.0, fix.accM, 1e-9)
        assertEquals(0, fix.rejectedCount)
    }

    @Test
    fun averageOfNothingIsNull() {
        assertNull(PositionAverager.average(emptyList()))
    }

    @Test
    fun headingAverageWrapsAroundNorth() {
        assertEquals(0.0, HeadingAverager.average(listOf(350.0, 10.0))!!, 1e-9)
        assertEquals(90.0, HeadingAverager.average(listOf(80.0, 100.0))!!, 1e-9)
        assertNull(HeadingAverager.average(emptyList()))
    }

    @Test
    fun setCapturePointFollowsTheProtocol() {
        val message = Protocol.setCapturePoint(CapturePointInput("n-hk01", "  Toit nord ", fix, 123.0, mars))
        assertEquals("control", message["type"])
        val command = message["command"] as Map<*, *>
        assertEquals("setCapturePoint", command["action"])
        val point = command["point"] as Map<*, *>
        assertEquals("n-hk01", point["targetNodeId"])
        assertEquals("Toit nord", point["name"])
        assertEquals(48.8101935, point["lat"])
        assertEquals(162.0, point["altM"])
        assertEquals(3.2, point["accM"])
        assertNull(point["aimAzimuthDeg"])
        assertEquals("MARS MA-WO-UWB (omni large bande)", point["antennaLabel"])
        assertEquals(
            """{"kind":"omni","gainDbi":3,"beamwidthDeg":360,"frontBackDb":0}""",
            Json.write(point["antenna"]),
        )
    }

    @Test
    fun directiveAntennaCarriesItsAim() {
        val point = (Protocol.setCapturePoint(CapturePointInput("n-1", "Mât", fix, -12.34, yagi))["command"] as Map<*, *>)["point"] as Map<*, *>
        assertEquals(347.7, point["aimAzimuthDeg"])
        assertEquals("directive", (point["antenna"] as Map<*, *>)["kind"])
    }

    @Test
    fun clearCapturePointTargetsTheStation() {
        assertEquals(
            """{"type":"control","command":{"action":"clearCapturePoint","targetNodeId":"n-hk01"}}""",
            Json.write(Protocol.clearCapturePoint("n-hk01")),
        )
    }
}
