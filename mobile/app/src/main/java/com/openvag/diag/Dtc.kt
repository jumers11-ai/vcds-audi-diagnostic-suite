package com.openvag.diag

import android.content.Context
import org.json.JSONObject

data class DtcEntry(
    val code: String,
    val description: String,
    val source: String,
    val statusByte: Int? = null,
    val ecu: String? = null
) {
    /** ISO 14229-1 DTC status bits, used by the UDS path. */
    val statusText: String?
        get() = statusByte?.let { s ->
            buildList {
                if (s and 0x01 != 0) add("testFailed")
                if (s and 0x02 != 0) add("testFailedThisCycle")
                if (s and 0x04 != 0) add("pending")
                if (s and 0x08 != 0) add("confirmed")
                if (s and 0x40 != 0) add("unconfirmedThisCycle")
                if (s and 0x80 != 0) add("warningIndicatorRequested")
            }.joinToString(", ").ifEmpty { "no active bits" }
        }
}

/**
 * Fault code decoding for both the generic OBD-II path (Mode 03/07)
 * and the VAG UDS path (service 0x19 subfunction 0x02).
 */
object DtcDecoder {

    private val LETTERS = charArrayOf('P', 'C', 'B', 'U')

    /** Two raw bytes -> "P0171" style code. */
    fun fromBytes(hi: Int, lo: Int): String? {
        if (hi == 0 && lo == 0) return null
        val letter = LETTERS[(hi shr 6) and 0x03]
        val d1 = (hi shr 4) and 0x03
        val d2 = hi and 0x0F
        val d3 = (lo shr 4) and 0x0F
        val d4 = lo and 0x0F
        return "%c%d%X%X%X".format(letter, d1, d2, d3, d4)
    }

    /**
     * Mode 03 / Mode 07 response.
     * With ATH1 each line is `7E8 06 43 02 01 71 00 00`; the 0x43/0x47 byte
     * marks the start of the DTC list.
     */
    fun parseMode03(lines: List<String>): List<DtcEntry> {
        val out = LinkedHashMap<String, DtcEntry>()
        for (line in lines) {
            val bytes = HexUtil.toBytes(line)
            val start = bytes.indexOfFirst { it == 0x43 || it == 0x47 }
            if (start < 0) continue
            val ecu = HexUtil.detectEcu(line)
            // Byte after the service id is the DTC count on CAN; skip it when odd-sized.
            var i = start + 1
            val remaining = bytes.size - i
            if (remaining % 2 == 1) i += 1
            while (i + 1 < bytes.size) {
                fromBytes(bytes[i], bytes[i + 1])?.let { code ->
                    out[code] = DtcEntry(code, "", "OBD-II Mode 03", ecu = ecu)
                }
                i += 2
            }
        }
        return out.values.toList()
    }

    /**
     * UDS ReadDTCInformation (0x19 0x02) response: `59 02 <availMask>` then
     * repeating 3-byte DTC + 1 status byte. Matches udsoncan/ReadDTCInformation.py.
     */
    fun parseUds1902(lines: List<String>): List<DtcEntry> {
        val out = LinkedHashMap<String, DtcEntry>()
        for (line in lines) {
            val bytes = HexUtil.toBytes(line)
            val start = bytes.indexOfFirst { it == 0x59 }
            if (start < 0 || start + 2 >= bytes.size) continue
            if (bytes[start + 1] != 0x02) continue
            val ecu = HexUtil.detectEcu(line)
            var i = start + 3 // skip 59 02 <availability mask>
            while (i + 3 < bytes.size) {
                val code = fromBytes(bytes[i], bytes[i + 1])
                val ff = bytes[i + 2]
                val status = bytes[i + 3]
                if (code != null) {
                    val full = if (ff != 0) "$code-%02X".format(ff) else code
                    out[full] = DtcEntry(code, "", "UDS 19 02", statusByte = status, ecu = ecu)
                }
                i += 4
            }
        }
        return out.values.toList()
    }

    /** True when the ECU answered with a negative response (0x7F). */
    fun negativeResponse(lines: List<String>): String? {
        for (line in lines) {
            val bytes = HexUtil.toBytes(line)
            val i = bytes.indexOfFirst { it == 0x7F }
            if (i >= 0 && i + 2 < bytes.size) {
                return "NRC 0x%02X on service 0x%02X (%s)".format(
                    bytes[i + 2], bytes[i + 1], nrcName(bytes[i + 2])
                )
            }
        }
        return null
    }

    private fun nrcName(nrc: Int): String = when (nrc) {
        0x10 -> "generalReject"
        0x11 -> "serviceNotSupported"
        0x12 -> "subFunctionNotSupported"
        0x13 -> "incorrectMessageLength"
        0x22 -> "conditionsNotCorrect"
        0x31 -> "requestOutOfRange"
        0x33 -> "securityAccessDenied"
        0x35 -> "invalidKey"
        0x78 -> "responsePending"
        0x7F -> "serviceNotSupportedInActiveSession"
        else -> "unknown"
    }
}

/**
 * DTC text tables bundled from assets/: Audi and VW specific tables take
 * precedence over the generic OBD table, as the project README recommends.
 */
class DtcDatabase private constructor(
    private val audi: Map<String, String>,
    private val vw: Map<String, String>,
    private val generic: Map<String, String>
) {
    fun describe(code: String, brand: Brand): String {
        val c = code.uppercase()
        val ordered = when (brand) {
            Brand.AUDI -> listOf(audi to "Audi", vw to "VW", generic to "OBD-II")
            Brand.VW -> listOf(vw to "VW", audi to "Audi", generic to "OBD-II")
            Brand.GENERIC -> listOf(generic to "OBD-II", audi to "Audi", vw to "VW")
        }
        for ((table, _) in ordered) {
            table[c]?.let { return it }
        }
        return "No description in bundled tables"
    }

    fun sourceOf(code: String, brand: Brand): String {
        val c = code.uppercase()
        val ordered = when (brand) {
            Brand.AUDI -> listOf(audi to "Audi table", vw to "VW table", generic to "Generic OBD")
            Brand.VW -> listOf(vw to "VW table", audi to "Audi table", generic to "Generic OBD")
            Brand.GENERIC -> listOf(generic to "Generic OBD", audi to "Audi table", vw to "VW table")
        }
        for ((table, label) in ordered) if (table.containsKey(c)) return label
        return "unknown"
    }

    val size: Int get() = audi.size + vw.size + generic.size

    enum class Brand { AUDI, VW, GENERIC }

    companion object {
        fun load(context: Context): DtcDatabase = DtcDatabase(
            audi = readNested(context, "audi_dtc.json"),
            vw = readNested(context, "volkswagen_dtc.json"),
            generic = readFlat(context, "dtc_db.json")
        )

        private fun asset(context: Context, name: String): String =
            context.assets.open(name).bufferedReader().use { it.readText() }

        private fun readNested(context: Context, name: String): Map<String, String> = try {
            val root = JSONObject(asset(context, name))
            val dtcs = root.optJSONObject("dtcs") ?: root
            flatten(dtcs)
        } catch (e: Exception) {
            emptyMap()
        }

        private fun readFlat(context: Context, name: String): Map<String, String> = try {
            flatten(JSONObject(asset(context, name)))
        } catch (e: Exception) {
            emptyMap()
        }

        private fun flatten(obj: JSONObject): Map<String, String> {
            val map = HashMap<String, String>()
            val keys = obj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                map[k.uppercase()] = obj.optString(k)
            }
            return map
        }
    }
}
