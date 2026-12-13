package fr.hackathon54.coeur

typealias JsonObject = Map<String, Any?>

object Json {
    fun write(value: Any?): String = StringBuilder().also { append(it, value) }.toString()

    private fun append(out: StringBuilder, value: Any?) {
        when (value) {
            null -> out.append("null")
            is String -> appendString(out, value)
            is Boolean -> out.append(value)
            is Int, is Long, is Short, is Byte -> out.append(value)
            is Number -> appendDouble(out, value.toDouble())
            is Map<*, *> -> appendObject(out, value)
            is Iterable<*> -> appendArray(out, value)
            is DoubleArray -> appendArray(out, value.asIterable())
            is IntArray -> appendArray(out, value.asIterable())
            else -> appendString(out, value.toString())
        }
    }

    private fun appendDouble(out: StringBuilder, value: Double) {
        when {
            !value.isFinite() -> out.append("null")
            value == Math.rint(value) && kotlin.math.abs(value) < 1e15 -> out.append(value.toLong())
            else -> out.append(value)
        }
    }

    private fun appendObject(out: StringBuilder, map: Map<*, *>) {
        out.append('{')
        map.entries.forEachIndexed { index, (key, value) ->
            if (index > 0) out.append(',')
            appendString(out, key.toString())
            out.append(':')
            append(out, value)
        }
        out.append('}')
    }

    private fun appendArray(out: StringBuilder, values: Iterable<*>) {
        out.append('[')
        values.forEachIndexed { index, value ->
            if (index > 0) out.append(',')
            append(out, value)
        }
        out.append(']')
    }

    private fun appendString(out: StringBuilder, value: String) {
        out.append('"')
        for (char in value) {
            when {
                char == '"' -> out.append("\\\"")
                char == '\\' -> out.append("\\\\")
                char == '\n' -> out.append("\\n")
                char == '\r' -> out.append("\\r")
                char == '\t' -> out.append("\\t")
                char < ' ' -> out.append("\\u%04x".format(char.code))
                else -> out.append(char)
            }
        }
        out.append('"')
    }
}
