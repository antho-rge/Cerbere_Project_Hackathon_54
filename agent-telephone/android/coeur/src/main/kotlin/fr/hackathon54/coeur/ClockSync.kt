package fr.hackathon54.coeur

data class ClockSample(val offsetMs: Double, val delayMs: Double)

class ClockSync(private val windowSize: Int = 8) {
    private val samples = ArrayDeque<ClockSample>()

    fun onPong(t0: Long, t1: Long, t2: Long, receivedAt: Long): ClockSample {
        val sample = ClockSample(
            offsetMs = ((t1 - t0) + (t2 - receivedAt)) / 2.0,
            delayMs = ((receivedAt - t0) - (t2 - t1)).toDouble(),
        )
        samples.addLast(sample)
        while (samples.size > windowSize) samples.removeFirst()
        return best ?: sample
    }

    val best: ClockSample?
        get() = samples.minByOrNull { it.delayMs }

    fun serverTime(localMs: Long): Long = localMs + (best?.offsetMs?.toLong() ?: 0L)
}
