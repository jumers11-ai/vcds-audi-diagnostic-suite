package com.openvag.diag

import java.io.IOException

/**
 * ELM327 command layer.
 *
 * Init sequence and no-data markers follow obd/obd_scan.py from the source project:
 *   INIT_COMMANDS_BASE = ATZ, ATE0, ATL0, ATS0, ATH1
 *   INIT_COMMANDS_TAIL = ATDPN, ATI, AT@1
 */
class Elm327(private val transport: Transport) {

    companion object {
        val INIT_COMMANDS_BASE = listOf("ATZ", "ATE0", "ATL0", "ATS0", "ATH1")
        val INIT_COMMANDS_TAIL = listOf("ATDPN", "ATI", "AT@1")

        /** ATSP0 auto-search costs 10-30 s on many adapters, so fixed CAN is tried first. */
        val PROTOCOL_FALLBACKS = listOf("ATSP6", "ATSP7", "ATSP0")

        val NO_DATA_MARKERS = setOf(
            "SEARCHING...", "SEARCHING", "STOPPED", "NO DATA",
            "UNABLE TO CONNECT", "ERROR", "BUS INIT: ERROR",
            "CAN ERROR", "BUFFER FULL", "?", ""
        )

        const val PROMPT = '>'
    }

    data class Reply(val command: String, val raw: String, val lines: List<String>) {
        val isNoData: Boolean
            get() = lines.isEmpty() || lines.all { it.uppercase() in NO_DATA_MARKERS }
    }

    private val readBuffer = ByteArray(4096)

    /** Sends one command and reads until the ELM327 prompt or timeout. */
    @Throws(IOException::class)
    fun send(command: String, timeoutMs: Long = 4_000, settleMs: Long = 0): Reply {
        transport.write((command + "\r").toByteArray(Charsets.US_ASCII))
        if (settleMs > 0) Thread.sleep(settleMs)

        val sb = StringBuilder()
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val n = try {
                transport.read(readBuffer)
            } catch (e: java.net.SocketTimeoutException) {
                if (sb.contains(PROMPT)) break else continue
            }
            if (n <= 0) {
                if (sb.contains(PROMPT)) break
                Thread.sleep(10)
                continue
            }
            sb.append(String(readBuffer, 0, n, Charsets.US_ASCII))
            if (sb.contains(PROMPT)) break
        }

        val raw = sb.toString()
        val lines = raw
            .replace("\r", "\n")
            .split("\n")
            .map { it.trim().removeSuffix(">").trim() }
            .filter { it.isNotEmpty() && !it.equals(command, ignoreCase = true) }

        return Reply(command, raw, lines)
    }

    /**
     * Runs the full adapter bring-up. Returns the log of every exchange so the
     * UI can show exactly what the adapter answered.
     */
    @Throws(IOException::class)
    fun initialize(onStep: (String, String) -> Unit = { _, _ -> }): Boolean {
        for (cmd in INIT_COMMANDS_BASE) {
            // ATZ resets the chip and needs a longer settle than the rest.
            val settle = if (cmd == "ATZ") 350L else 80L
            val r = send(cmd, timeoutMs = 5_000, settleMs = settle)
            onStep(cmd, r.lines.joinToString(" | "))
        }

        var protocolOk = false
        for (proto in PROTOCOL_FALLBACKS) {
            val r = send(proto, timeoutMs = 3_000, settleMs = 80)
            onStep(proto, r.lines.joinToString(" | "))
            // 0100 is the supported-PID bitmap probe: a real answer means the bus talks.
            val probe = send("0100", timeoutMs = if (proto == "ATSP0") 30_000 else 10_000)
            onStep("0100", probe.lines.joinToString(" | "))
            if (!probe.isNoData) {
                protocolOk = true
                break
            }
        }

        for (cmd in INIT_COMMANDS_TAIL) {
            val r = send(cmd, timeoutMs = 3_000, settleMs = 60)
            onStep(cmd, r.lines.joinToString(" | "))
        }
        return protocolOk
    }

    /** Battery voltage straight from the adapter pin, not a PID. */
    @Throws(IOException::class)
    fun readVoltage(): Double? {
        val r = send("ATRV", timeoutMs = 2_000)
        val text = r.lines.joinToString(" ")
        return Regex("([0-9]+\\.?[0-9]*)\\s*V?", RegexOption.IGNORE_CASE)
            .find(text)?.groupValues?.get(1)?.toDoubleOrNull()
    }

    /** Targets one ECU by header, e.g. 0x7E0 for engine (see vag_uds_modules.json). */
    @Throws(IOException::class)
    fun setHeader(canId: String): Reply = send("ATSH${canId.removePrefix("0x").uppercase()}")

    @Throws(IOException::class)
    fun setReceiveFilter(canId: String): Reply =
        send("ATCRA${canId.removePrefix("0x").uppercase()}")

    @Throws(IOException::class)
    fun clearReceiveFilter(): Reply = send("ATCRA")
}
