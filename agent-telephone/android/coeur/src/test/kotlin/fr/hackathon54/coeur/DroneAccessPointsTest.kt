package fr.hackathon54.coeur

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DroneAccessPointsTest {
    @Test
    fun everyCatalogueRuleCompiles() {
        DroneBases.networkNameRules.forEach { rule -> Regex(rule.ssidPattern) }
        assertTrue(DroneBases.networkNameRules.size >= 30)
        assertTrue(DroneBases.makerPrefixes.size >= 50)
    }

    @Test
    fun catalogueRuleWithItsMacPrefixIsTrustedMost() {
        val match = DroneAccessPoints.classify("Mavic_Air_1234", "60:60:1F:AA:BB:CC")!!
        assertEquals("DJI", match.vendor)
        assertEquals("Mavic", match.model)
        assertEquals("dji", match.signature)
        assertEquals(0.95, match.confidence, 1e-9)
        assertTrue(match.reason.contains("dji_mavic"))
    }

    @Test
    fun catalogueRuleWithAnotherMacIsKeptWithLessConfidence() {
        val match = DroneAccessPoints.classify("JumpingSumo-b012345", "12:34:56:78:9a:bc")!!
        assertEquals("Parrot", match.vendor)
        assertEquals("Jumping Sumo", match.model)
        assertEquals(0.75, match.confidence, 1e-9)
    }

    @Test
    fun ruleSharedByGenericChipsPicksTheOneMatchingTheMac() {
        val match = DroneAccessPoints.classify("YD-UFO-1234", "e8:ab:fa:00:00:01")!!
        assertEquals("Attop", match.vendor)
        assertTrue(match.reason.contains("yd_ufo_6"))
        assertEquals(0.95, match.confidence, 1e-9)
    }

    @Test
    fun genericChipPrefixAloneIsNotADrone() {
        assertNull(DroneAccessPoints.classify("Livebox-A1B2", "e0:b9:4d:00:00:01"))
        assertNull(DroneAccessPoints.classify(null, "4c:0f:c7:00:00:01"))
    }

    @Test
    fun handWrittenPatternsStillWin() {
        assertEquals("Tello", DroneAccessPoints.classify("TELLO-AB12CD", "60:60:1f:00:00:01")!!.model)
        assertEquals("Anafi", DroneAccessPoints.classify("ANAFI-123456", null)!!.model)
        assertEquals("drone jouet Wi-Fi", DroneAccessPoints.classify("ESSAI54-FAUX-DRONE", "8e:bf:ea:8f:8e:3c")!!.model)
    }

    @Test
    fun makerIsFoundByTheLongestPrefix() {
        assertEquals("Autel Robotics", DroneAccessPoints.makerOf("18:D7:93:6A:00:01"))
        assertNull(DroneAccessPoints.makerOf("18:D7:93:1A:00:01"))
        assertEquals("Skydio", DroneAccessPoints.classify(null, skydioAddress())!!.vendor)
    }

    @Test
    fun randomAddressesNeverGiveAMaker() {
        assertTrue(DroneAccessPoints.isLocallyAdministered("8e:bf:ea:8f:8e:3c"))
        assertFalse(DroneAccessPoints.isLocallyAdministered("60:60:1f:00:00:01"))
        assertNull(DroneAccessPoints.makerOf("62:60:1f:00:00:01"))
    }

    @Test
    fun osmoCamerasAreNotReported() {
        assertNull(DroneAccessPoints.classify("OSMO_ACTION_1234", "12:34:56:00:00:01"))
    }

    private fun skydioAddress(): String {
        val prefix = DroneBases.makerPrefixes.first { it.vendor == "Skydio" }.prefix
        return prefix.padEnd(12, '0').chunked(2).joinToString(":")
    }
}
