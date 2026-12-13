package fr.hackathon54.coeur

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProtocolTest {
    @Test
    fun helloDeclaresPhoneWifiAgent() {
        val hello = Protocol.hello("tel-1", "Alpha", RadioCapabilities(true, true, false, true, true), "0.1")
        assertEquals("phone", hello["kind"])
        assertEquals("phone-wifi", hello["agentClass"])
        val caps = hello["caps"] as Map<*, *>
        assertEquals(listOf("wifi", "ble"), caps["radios"])
        assertEquals(0, caps["calDbm"])
        assertEquals(true, caps["remoteId"])
    }

    @Test
    fun poseOmitsMissingFields() {
        val pose = Protocol.pose("tel-1", 10, Pose(48.69, 6.18, accM = 4.56))
        assertEquals(4.6, pose["accM"])
        assertEquals(false, pose.containsKey("headingDeg"))
    }

    @Test
    fun jsonWriterProducesCompactValidJson() {
        val text = Json.write(mapOf("a" to 1, "b" to listOf(1.5, null, "x\"y"), "c" to 2_437_000_000L, "d" to Double.NaN, "e" to 3.0))
        assertEquals("""{"a":1,"b":[1.5,null,"x\"y"],"c":2437000000,"d":null,"e":3}""", text)
    }

    @Test
    fun clockSyncKeepsLowestDelaySample() {
        val clock = ClockSync()
        clock.onPong(t0 = 1_000, t1 = 1_550, t2 = 1_551, receivedAt = 1_200)
        val best = clock.onPong(t0 = 2_000, t1 = 2_520, t2 = 2_521, receivedAt = 2_040)
        assertEquals(500.5, best.offsetMs, 1e-9)
        assertEquals(39.0, best.delayMs, 1e-9)
        assertEquals(10_500L, clock.serverTime(10_000))
    }

    @Test
    fun serverAddressFromVariousInputs() {
        val lan = ServerAddress.parse("192.168.1.20")!!
        assertEquals("ws://192.168.1.20:8780/ws", lan.webSocketUrl)
        assertEquals("http://192.168.1.20:8780/?agent=ecran&vue=commandement&sw=0", lan.mapUrl)
        val tunnel = ServerAddress.parse("https://abc.trycloudflare.com/?vue=operateur")!!
        assertEquals("wss://abc.trycloudflare.com/ws", tunnel.webSocketUrl)
        val explicit = ServerAddress.parse("http://10.0.0.2:8795/")!!
        assertEquals("ws://10.0.0.2:8795/ws", explicit.webSocketUrl)
        assertNull(ServerAddress.parse("   "))
    }

    @Test
    fun accessPointClassification() {
        assertEquals("Parrot", DroneAccessPoints.classify("ANAFI-123456", null)!!.vendor)
        assertEquals("dji", DroneAccessPoints.classify(null, "60:60:1F:00:00:01")!!.signature)
        assertEquals("drone jouet Wi-Fi", DroneAccessPoints.classify("DRONE-TEST", null)!!.model)
        assertNull(DroneAccessPoints.classify("Freebox-12", "f4:ca:e5:00:00:01"))
        assertEquals(36, DroneAccessPoints.channelOfFrequency(5180))
        assertEquals(6, DroneAccessPoints.channelOfFrequency(2437))
    }
}
