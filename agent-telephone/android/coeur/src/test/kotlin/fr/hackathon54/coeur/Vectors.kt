package fr.hackathon54.coeur

object Vectors {
    private val text: String by lazy {
        val stream = Vectors::class.java.classLoader.getResourceAsStream("vectors.json")
            ?: error("vectors.json introuvable dans les ressources de test")
        stream.bufferedReader().use { it.readText() }
    }

    fun bytes(name: String): ByteArray {
        val hex = Regex("\"$name\"\\s*:\\s*\"([0-9a-f]+)\"").find(text)?.groupValues?.get(1) ?: error("vecteur absent: $name")
        return hex.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    }

    fun reference(name: String): Double {
        val raw = Regex("\"$name\"\\s*:\\s*(-?[0-9.]+)").find(text)?.groupValues?.get(1) ?: error("référence absente: $name")
        return raw.toDouble()
    }
}
