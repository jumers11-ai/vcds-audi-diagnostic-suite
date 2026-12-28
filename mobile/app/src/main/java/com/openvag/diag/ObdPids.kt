package com.openvag.diag

import kotlin.math.roundToInt

/**
 * SAE J1979 Mode 01 PID names and decoders.
 * Ported from obd/obd_pids.py and obd/obd_decode.py in the source project.
 */
object ObdPids {

    val MODE01_DISCOVERY = listOf("0100", "0120", "0140", "0160", "0180", "01A0", "01C0")
    val MODE09_INFO = listOf("0902", "0904", "0906", "090A", "090D")

    data class Metric(
        val pid: String,
        val name: String,
        val value: Double,
        val unit: String
    ) {
        val display: String
            get() = if (value == value.roundToInt().toDouble() && unit != "V")
                "${value.roundToInt()} $unit".trim()
            else
                "${(value * 100).roundToInt() / 100.0} $unit".trim()
    }

    /** The PIDs polled on the live-data screen, in display order. */
    val LIVE_PIDS = listOf("0C", "0D", "05", "0F", "11", "04", "2F", "42", "0B", "10")

    val PID_NAMES: Map<String, String> = mapOf(
        "04" to "Calculated engine load",
        "05" to "Coolant temperature",
        "0B" to "Intake manifold pressure",
        "0C" to "Engine RPM",
        "0D" to "Vehicle speed",
        "0E" to "Timing advance",
        "0F" to "Intake air temperature",
        "10" to "MAF air flow rate",
        "11" to "Throttle position",
        "1F" to "Runtime since start",
        "21" to "Distance with MIL on",
        "2F" to "Fuel level",
        "33" to "Barometric pressure",
        "42" to "Control module voltage",
        "43" to "Absolute load value",
        "46" to "Ambient air temperature",
        "5C" to "Engine oil temperature"
    )

    /**
     * Decodes one Mode 01 data payload (bytes after `41 <pid>`).
     * Formulas match decode_mode01 in obd/obd_decode.py.
     */
    fun decode(pid: String, data: List<Int>): Metric? {
        val name = PID_NAMES[pid.uppercase()] ?: "PID $pid"
        fun a() = data.getOrNull(0)
        fun b() = data.getOrNull(1)
        return when (pid.uppercase()) {
            "0C" -> a()?.let { h -> b()?.let { l -> Metric(pid, name, ((h shl 8) or l) / 4.0, "rpm") } }
            "0D" -> a()?.let { Metric(pid, name, it.toDouble(), "km/h") }
            "05" -> a()?.let { Metric(pid, name, (it - 40).toDouble(), "\u00B0C") }
            "0F" -> a()?.let { Metric(pid, name, (it - 40).toDouble(), "\u00B0C") }
            "46" -> a()?.let { Metric(pid, name, (it - 40).toDouble(), "\u00B0C") }
            "5C" -> a()?.let { Metric(pid, name, (it - 40).toDouble(), "\u00B0C") }
            "11" -> a()?.let { Metric(pid, name, it * 100.0 / 255.0, "%") }
            "04" -> a()?.let { Metric(pid, name, it * 100.0 / 255.0, "%") }
            "2F" -> a()?.let { Metric(pid, name, it * 100.0 / 255.0, "%") }
            "43" -> a()?.let { h -> b()?.let { l -> Metric(pid, name, ((h shl 8) or l) * 100.0 / 255.0, "%") } }
            "42" -> a()?.let { h -> b()?.let { l -> Metric(pid, name, ((h shl 8) or l) / 1000.0, "V") } }
            "0B" -> a()?.let { Metric(pid, name, it.toDouble(), "kPa") }
            "33" -> a()?.let { Metric(pid, name, it.toDouble(), "kPa") }
            "10" -> a()?.let { h -> b()?.let { l -> Metric(pid, name, ((h shl 8) or l) / 100.0, "g/s") } }
            "0E" -> a()?.let { Metric(pid, name, it / 2.0 - 64.0, "\u00B0") }
            "1F" -> a()?.let { h -> b()?.let { l -> Metric(pid, name, ((h shl 8) or l).toDouble(), "s") } }
            "21" -> a()?.let { h -> b()?.let { l -> Metric(pid, name, ((h shl 8) or l).toDouble(), "km") } }
            else -> null
        }
    }

    /**
     * Pulls the `41 <pid> <data...>` payload out of an ATH1 response line.
     * With headers on, each line looks like: `7E8 03 41 0C 1A F8`.
     */
    fun parseMode01Response(pid: String, lines: List<String>): Map<String, Metric> {
        val out = LinkedHashMap<String, Metric>()
        for (line in lines) {
            val bytes = HexUtil.toBytes(line)
            if (bytes.size < 3) continue
            val idx = bytes.indexOfFirst { it == 0x41 }
            if (idx < 0 || idx + 1 >= bytes.size) continue
            val respPid = HexUtil.byteToHex(bytes[idx + 1])
            if (!respPid.equals(pid, ignoreCase = true)) continue
            val ecu = HexUtil.detectEcu(line) ?: "ECU"
            decode(respPid, bytes.drop(idx + 2))?.let { out[ecu] = it }
        }
        return out
    }
}

object HexUtil {
    private val HEX_TOKEN = Regex("\\b[0-9A-Fa-f]{2,3}\\b")

    /** Extracts hex byte values from an adapter line, ignoring CAN-ID tokens. */
    fun toBytes(line: String): List<Int> {
        val cleaned = line.trim().replace(Regex("[^0-9A-Fa-f ]"), " ")
        val tokens = cleaned.split(Regex("\\s+")).filter { it.isNotEmpty() }
        val out = ArrayList<Int>()
        for (t in tokens) {
            when {
                t.length == 2 -> t.toIntOrNull(16)?.let { out.add(it) }
                t.length == 3 -> { /* 11-bit CAN ID header, not payload */ }
                t.length % 2 == 0 -> t.chunked(2).forEach { c -> c.toIntOrNull(16)?.let { out.add(it) } }
            }
        }
        return out
    }

    fun byteToHex(v: Int): String = "%02X".format(v and 0xFF)

    /** Returns the responding CAN ID when ATH1 headers are enabled. */
    fun detectEcu(line: String): String? =
        Regex("^\\s*([0-9A-Fa-f]{3})\\b").find(line)?.groupValues?.get(1)?.uppercase()
}
