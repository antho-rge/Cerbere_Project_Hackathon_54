package fr.hackathon54.coeur

data class DroneWifiMatch(
    val vendor: String,
    val model: String,
    val reason: String,
    val confidence: Double,
    val signature: String,
)

data class NetworkNameRule(
    val id: String,
    val vendor: String,
    val model: String?,
    val ssidPattern: String,
    val macPrefix: String?,
)

data class MakerPrefix(val prefix: String, val vendor: String)

private data class SsidPattern(
    val regex: Regex,
    val vendor: String,
    val model: String,
    val confidence: Double,
    val signature: String,
)

object DroneAccessPoints {
    private const val UNKNOWN = "inconnu"
    private const val LOCALLY_ADMINISTERED_BIT = 0x02
    private const val MAKER_ONLY_CONFIDENCE = 0.6
    private const val MAKER_BOOST = 0.05
    private const val MAX_CONFIDENCE = 0.99
    private const val RULE_WITH_EXPECTED_MAC = 0.95
    private const val RULE_WITHOUT_MAC = 0.85
    private const val RULE_WITH_OTHER_MAC = 0.75

    private val specificPatterns = listOf(
        SsidPattern(Regex("^RID-[0-9A-Z]{8,20}$"), UNKNOWN, "Remote ID (SSID RID-<série>)", 0.9, "wifi"),
        SsidPattern(Regex("^TELLO-[0-9A-F]{6}$", RegexOption.IGNORE_CASE), "Ryze/DJI", "Tello", 0.95, "wifi"),
        SsidPattern(Regex("^ANAFI", RegexOption.IGNORE_CASE), "Parrot", "Anafi", 0.9, "wifi"),
    )

    private val familyPatterns = listOf(
        SsidPattern(Regex("^(Bebop|BebopDrone|Disco|SkyController)", RegexOption.IGNORE_CASE), "Parrot", "Bebop/Disco", 0.9, "wifi"),
        SsidPattern(
            Regex("^(Spark|Mavic ?Air|MavicAir|Mini ?SE|TELLO|Phantom|PHANTOM)[-_ ]", RegexOption.IGNORE_CASE),
            "DJI", "DJI Wi-Fi", 0.85, "dji",
        ),
        SsidPattern(Regex("^(DJI|dji)[-_ ]"), "DJI", "DJI", 0.7, "dji"),
        SsidPattern(Regex("(drone|fpv|uav|quadcopter|wifi[-_ ]?uav)", RegexOption.IGNORE_CASE), "générique", "drone jouet Wi-Fi", 0.5, "wifi"),
    )

    private val catalogueRules: List<Pair<NetworkNameRule, Regex>> by lazy {
        DroneBases.networkNameRules.mapNotNull { rule ->
            runCatching { rule to Regex(rule.ssidPattern) }.getOrNull()
        }
    }

    private val makerPrefixesLongestFirst: List<MakerPrefix> by lazy {
        DroneBases.makerPrefixes.sortedByDescending { it.prefix.length }
    }

    val DJI_DRONE_ID_ELEMENT = DroneWifiMatch("DJI", "DJI (DroneID dans la balise Wi-Fi)", "élément constructeur 26:37:12", 0.95, "dji")
    val FOLLOWED_BY_ORDER = DroneWifiMatch(UNKNOWN, UNKNOWN, "adresse suivie sur ordre", 0.5, "wifi")

    fun classify(ssid: String?, bssid: String?): DroneWifiMatch? {
        val mac = hexDigitsOf(bssid)
        val maker = makerOf(mac)
        val name = ssid.orEmpty()
        return patternMatch(specificPatterns, name, maker)
            ?: catalogueMatch(name, mac)
            ?: patternMatch(familyPatterns, name, maker)
            ?: maker?.let { DroneWifiMatch(it, UNKNOWN, "préfixe MAC constructeur ${mac.take(6)}", MAKER_ONLY_CONFIDENCE, signatureOf(it)) }
    }

    fun isLocallyAdministered(bssid: String?): Boolean {
        val firstOctet = hexDigitsOf(bssid).take(2).toIntOrNull(16) ?: return false
        return firstOctet and LOCALLY_ADMINISTERED_BIT != 0
    }

    fun makerOf(bssid: String?): String? {
        val mac = hexDigitsOf(bssid)
        if (mac.length < 6 || isLocallyAdministered(mac)) return null
        return makerPrefixesLongestFirst.firstOrNull { mac.startsWith(it.prefix) }?.vendor
    }

    private fun hexDigitsOf(bssid: String?): String =
        bssid.orEmpty().lowercase().filter { it in '0'..'9' || it in 'a'..'f' }

    private fun signatureOf(vendor: String): String = if (vendor.startsWith("DJI", ignoreCase = true)) "dji" else "wifi"

    private fun patternMatch(patterns: List<SsidPattern>, name: String, maker: String?): DroneWifiMatch? {
        if (name.isEmpty()) return null
        val pattern = patterns.firstOrNull { it.regex.containsMatchIn(name) } ?: return null
        val boost = if (maker != null) MAKER_BOOST else 0.0
        return DroneWifiMatch(pattern.vendor, pattern.model, "SSID $name", minOf(MAX_CONFIDENCE, pattern.confidence + boost), pattern.signature)
    }

    private fun catalogueMatch(name: String, mac: String): DroneWifiMatch? {
        if (name.isEmpty()) return null
        val matching = catalogueRules.filter { (_, regex) -> regex.containsMatchIn(name) }
        val (rule, _) = matching.firstOrNull { (rule, _) -> rule.macPrefix != null && mac.startsWith(rule.macPrefix) }
            ?: matching.firstOrNull()
            ?: return null
        val confidence = when {
            rule.macPrefix == null -> RULE_WITHOUT_MAC
            mac.startsWith(rule.macPrefix) -> RULE_WITH_EXPECTED_MAC
            else -> RULE_WITH_OTHER_MAC
        }
        return DroneWifiMatch(rule.vendor, rule.model ?: UNKNOWN, "SSID $name (règle ${rule.id})", confidence, signatureOf(rule.vendor))
    }

    fun channelOfFrequency(frequencyMhz: Int): Int? = when (frequencyMhz) {
        2484 -> 14
        in 2412..2472 -> (frequencyMhz - 2407) / 5
        in 5160..5885 -> (frequencyMhz - 5000) / 5
        else -> null
    }
}
