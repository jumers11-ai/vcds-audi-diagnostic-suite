package com.openvag.diag

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.random.Random

/**
 * In-process ELM327 simulator, so the app can be driven without an adapter or
 * a car. It is the on-device counterpart of `wwdiag emulator`
 * (engine/vendor/elm): same scenario names, same ECU addresses, same frame
 * shape `7E8 06 41 00 BE 3F A8 13`.
 *
 * Nothing here touches Bluetooth or the network — it answers from a simulated
 * vehicle state that moves on its own while the session runs.
 */
class DemoTransport(val scenario: Scenario) : Transport {

    enum class Scenario(val label: String, val description: String) {
        ENGINE_OFF("engineoff", "Ignition on, engine not running"),
        DEFAULT("default", "Generic OBD-II ECU, engine running, no stored codes"),
        CAR("car", "Audi-style car with stored faults, VIN and UDS modules")
    }

    companion object {
        private const val ECU_ENGINE_RESP = "7E8"
        private const val ECU_TRANS_RESP = "7E9"
        private const val PROMPT = "\r\r>"

        /** Clearly synthetic, and still a valid VIN charset (no I, O or Q). */
        const val DEMO_VIN = "WAUZZZ8KDEMVCDS01"
    }

    private val vehicle = DemoVehicle(scenario)
    private val outbox = StringBuilder()
    private val commandBuffer = StringBuilder()
    private var opened = false

    /** ATSH target; UDS scans switch this per module. */
    private var requestHeader = "7E0"
    private var receiveFilter: String? = null
    private var echo = false
    private var headersOn = true

    override val label: String get() = "Simulator (${scenario.label})"
    override val isOpen: Boolean get() = opened

    override fun open() {
        opened = true
        outbox.setLength(0)
        commandBuffer.setLength(0)
    }

    override fun close() {
        opened = false
    }

    override fun write(data: ByteArray) {
        if (!opened) throw java.io.IOException("Simulator not open")
        for (b in data) {
            val c = b.toInt().toChar()
            if (c == '\r' || c == '\n') {
                val cmd = commandBuffer.toString().trim()
                commandBuffer.setLength(0)
                if (cmd.isNotEmpty()) respond(cmd.uppercase().replace(" ", ""))
            } else {
                commandBuffer.append(c)
            }
        }
    }

    override fun read(buffer: ByteArray): Int {
        if (!opened) throw java.io.IOException("Simulator not open")
        if (outbox.isEmpty()) return 0
        val n = min(buffer.size, outbox.length)
        for (i in 0 until n) buffer[i] = outbox[i].code.toByte()
        outbox.delete(0, n)
        return n
    }

    // ---------------------------------------------------------------- replies

    private fun emit(vararg lines: String) {
        for (line in lines) outbox.append(line).append("\r")
        outbox.append(PROMPT)
    }

    private fun frame(ecu: String, data: List<Int>) : String {
        val body = data.joinToString(" ") { "%02X".format(it) }
        val sized = "%02X".format(data.size)
        return if (headersOn) "$ecu $sized $body" else "$sized $body"
    }

    private fun respond(cmd: String) {
        if (cmd.startsWith("AT")) { respondAt(cmd); return }

        // Adapter-level delay, so the UI behaves like it does on a real bus.
        Thread.sleep(Random.nextLong(15, 45))

        when {
            cmd.startsWith("01") && cmd.length >= 4 -> respondMode01(cmd.substring(2, 4))
            cmd == "03" || cmd == "07" -> respondStoredDtcs(cmd)
            cmd == "04" -> { vehicle.clearDtcs(); emit(frame(ECU_ENGINE_RESP, listOf(0x44))) }
            cmd.startsWith("09") && cmd.length >= 4 -> respondMode09(cmd.substring(2, 4))
            cmd.startsWith("19") -> respondUdsReadDtc(cmd)
            cmd.startsWith("22") -> emit(frame(ECU_ENGINE_RESP, listOf(0x7F, 0x22, 0x31))) // requestOutOfRange
            else -> emit("NO DATA")
        }
    }

    private fun respondAt(cmd: String) = when {
        cmd == "ATZ" -> { echo = false; headersOn = true; emit("ELM327 v1.5") }
        cmd == "ATE0" -> { echo = false; emit("OK") }
        cmd == "ATE1" -> { echo = true; emit("OK") }
        cmd == "ATH1" -> { headersOn = true; emit("OK") }
        cmd == "ATH0" -> { headersOn = false; emit("OK") }
        cmd == "ATI" -> emit("ELM327 v1.5")
        cmd == "AT@1" -> emit("WWDIAG SIMULATOR")
        cmd == "AT@2" -> emit("?")
        cmd == "ATRV" -> emit("%.1fV".format(vehicle.voltage()))
        cmd == "ATDPN" -> emit("6")
        cmd.startsWith("ATSP") -> emit("OK")
        cmd.startsWith("ATSH") -> { requestHeader = cmd.removePrefix("ATSH"); emit("OK") }
        cmd == "ATCRA" -> { receiveFilter = null; emit("OK") }
        cmd.startsWith("ATCRA") -> { receiveFilter = cmd.removePrefix("ATCRA"); emit("OK") }
        cmd.startsWith("ATST") || cmd.startsWith("ATAT") -> emit("OK")
        cmd == "ATL0" || cmd == "ATS0" || cmd == "ATL1" || cmd == "ATS1" -> emit("OK")
        else -> emit("OK")
    }

    private fun respondMode01(pid: String) {
        // 0100 is the supported-PID bitmap the init probe relies on.
        if (pid == "00") {
            emit(frame(ECU_ENGINE_RESP, listOf(0x41, 0x00, 0xBE, 0x3F, 0xA8, 0x13)))
            return
        }
        if (pid == "20" || pid == "40" || pid == "60" || pid == "80" || pid == "A0" || pid == "C0") {
            emit(frame(ECU_ENGINE_RESP, listOf(0x41, pid.toInt(16), 0x00, 0x00, 0x00, 0x00)))
            return
        }

        val data = vehicle.pidData(pid)
        if (data == null) { emit("NO DATA"); return }

        val lines = mutableListOf(frame(ECU_ENGINE_RESP, listOf(0x41, pid.toInt(16)) + data))
        // Engine load and speed come back from the transmission ECU too, as on
        // a real multi-responder bus.
        if (scenario == Scenario.CAR && (pid == "04" || pid == "0D")) {
            lines.add(frame(ECU_TRANS_RESP, listOf(0x41, pid.toInt(16)) + data))
        }
        emit(*lines.toTypedArray())
    }

    private fun respondStoredDtcs(mode: String) {
        val codes = if (mode == "03") vehicle.storedDtcs() else vehicle.pendingDtcs()
        if (codes.isEmpty()) {
            // A real ECU answers Mode 03 with a zero count, not silence.
            emit(frame(ECU_ENGINE_RESP, listOf(if (mode == "03") 0x43 else 0x47, 0x00)))
            return
        }
        val service = if (mode == "03") 0x43 else 0x47
        val payload = mutableListOf(service, codes.size)
        codes.forEach { payload.add(it.first); payload.add(it.second) }
        emit(*isoTpFrames(ECU_ENGINE_RESP, payload).toTypedArray())
    }

    private fun respondMode09(pid: String) {
        when (pid) {
            "00" -> emit(frame(ECU_ENGINE_RESP, listOf(0x49, 0x00, 0x55, 0x00, 0x00, 0x00)))
            "02" -> {
                if (scenario == Scenario.ENGINE_OFF) { emit("NO DATA"); return }
                val payload = mutableListOf(0x49, 0x02, 0x01)
                DEMO_VIN.forEach { payload.add(it.code) }
                emit(*isoTpFrames(ECU_ENGINE_RESP, payload).toTypedArray())
            }
            "0A" -> {
                val name = "WWDIAG-SIM"
                val payload = mutableListOf(0x49, 0x0A, 0x01)
                name.forEach { payload.add(it.code) }
                emit(*isoTpFrames(ECU_ENGINE_RESP, payload).toTypedArray())
            }
            else -> emit("NO DATA")
        }
    }

    private fun respondUdsReadDtc(cmd: String) {
        if (scenario != Scenario.CAR) {
            emit(frame(respHeaderFor(requestHeader), listOf(0x7F, 0x19, 0x31)))
            return
        }
        val records = vehicle.udsDtcsFor(requestHeader)
        val resp = respHeaderFor(requestHeader)
        if (records.isEmpty()) {
            // Module answers, but reports nothing stored.
            emit(frame(resp, listOf(0x59, 0x02, 0xFF)))
            return
        }
        val payload = mutableListOf(0x59, 0x02, 0xFF)
        for (r in records) {
            payload.add(r.hi); payload.add(r.lo); payload.add(r.failureType); payload.add(r.status)
        }
        emit(*isoTpFrames(resp, payload).toTypedArray())
    }

    /**
     * The response ID the app told us to listen on (ATCRA) is authoritative,
     * since the VAG table pairs request and response per module. Without it,
     * fall back to the usual offsets: 0x7E0 answers on 0x7E8, other modules on
     * request + 0x6A.
     */
    private fun respHeaderFor(req: String): String {
        receiveFilter?.takeIf { it.length == 3 }?.let { return it.uppercase() }
        val v = req.toIntOrNull(16) ?: return ECU_ENGINE_RESP
        return "%03X".format(if (v in 0x7E0..0x7E7) v + 8 else v + 0x6A)
    }

    /** Splits a payload longer than 7 bytes into ISO-TP first/consecutive frames. */
    private fun isoTpFrames(ecu: String, payload: List<Int>): List<String> {
        if (payload.size <= 7) return listOf(frame(ecu, payload))

        val prefix = if (headersOn) "$ecu " else ""
        fun hex(bytes: List<Int>) = bytes.joinToString(" ") { "%02X".format(it) }

        val out = ArrayList<String>()
        val total = payload.size
        val pciHigh = 0x10 or ((total shr 8) and 0x0F)
        out.add(prefix + "%02X %02X %s".format(pciHigh, total and 0xFF, hex(payload.take(6))))

        var index = 6
        var sequence = 1
        while (index < total) {
            val chunk = payload.drop(index).take(7)
            out.add(prefix + "%02X %s".format(0x20 or (sequence and 0x0F), hex(chunk)))
            index += 7
            sequence += 1
        }
        return out
    }
}

/**
 * Simulated vehicle state. Values move with elapsed time rather than being
 * fixed, so the live screen shows a warm-up and a drive cycle instead of
 * constants.
 */
private class DemoVehicle(private val scenario: DemoTransport.Scenario) {

    private val startedAt = System.currentTimeMillis()
    private var dtcsCleared = false

    private val running: Boolean
        get() = scenario != DemoTransport.Scenario.ENGINE_OFF

    private fun seconds(): Double = (System.currentTimeMillis() - startedAt) / 1000.0

    fun voltage(): Double = if (running) 14.1 + 0.3 * sin(seconds() / 7.0) else 12.3

    /** Coolant climbs from ambient toward 90 degC over roughly three minutes. */
    private fun coolantC(): Int {
        if (!running) return 19
        val warm = 1.0 - Math.exp(-seconds() / 95.0)
        return (19 + 71 * warm).toInt()
    }

    private fun rpm(): Int {
        if (!running) return 0
        val idle = 820.0
        val cruise = 1450.0 + 520 * sin(seconds() / 11.0)
        return (if (speedKmh() < 3) idle + 40 * sin(seconds() / 2.0) else cruise).toInt()
    }

    /** A slow pull away, some cruising, then back to a stop, on repeat. */
    private fun speedKmh(): Int {
        if (!running) return 0
        val cycle = seconds() % 120.0
        return when {
            cycle < 15 -> 0
            cycle < 45 -> ((cycle - 15) * 2.1).toInt()
            cycle < 90 -> (63 + 14 * sin((cycle - 45) / 6.0)).toInt()
            cycle < 110 -> max(0, (63 - (cycle - 90) * 3.2).toInt())
            else -> 0
        }
    }

    private fun throttlePct(): Int {
        if (!running) return 0
        val base = if (speedKmh() < 3) 14.0 else 22.0 + 18 * abs(sin(seconds() / 9.0))
        return min(100, base.toInt())
    }

    fun pidData(pid: String): List<Int>? = when (pid.uppercase()) {
        "04" -> listOf((throttlePct() * 255 / 100).coerceIn(0, 255))
        "05" -> listOf(coolantC() + 40)
        "0B" -> listOf(if (running) 34 + throttlePct() / 2 else 101)
        "0C" -> rpm().let { val q = it * 4; listOf((q shr 8) and 0xFF, q and 0xFF) }
        "0D" -> listOf(speedKmh())
        "0E" -> listOf(if (running) 128 + 24 else 128)
        "0F" -> listOf(17 + 40)
        "10" -> {
            val maf = if (running) (180 + 420 * throttlePct() / 100) else 0
            listOf((maf shr 8) and 0xFF, maf and 0xFF)
        }
        "11" -> listOf((throttlePct() * 255 / 100).coerceIn(0, 255))
        "1F" -> seconds().toInt().let { listOf((it shr 8) and 0xFF, it and 0xFF) }
        "21" -> if (storedDtcs().isEmpty()) listOf(0, 0) else listOf(0, 12)
        "2F" -> listOf((0.62 * 255).toInt())
        "33" -> listOf(101)
        "42" -> (voltage() * 1000).toInt().let { listOf((it shr 8) and 0xFF, it and 0xFF) }
        "46" -> listOf(14 + 40)
        "5C" -> listOf(if (running) coolantC() + 8 + 40 else 19 + 40)
        else -> null
    }

    // ------------------------------------------------------------------ faults

    /**
     * Codes chosen so the bundled tables actually describe them:
     * P1136 is in both the Audi and VW tables (so brand precedence is visible),
     * P1101 is Audi-only, P0036 is in the generic OBD table only.
     */
    fun storedDtcs(): List<Pair<Int, Int>> {
        if (dtcsCleared || scenario != DemoTransport.Scenario.CAR) return emptyList()
        return listOf(0x11 to 0x36, 0x11 to 0x01, 0x00 to 0x36)
    }

    fun pendingDtcs(): List<Pair<Int, Int>> {
        if (dtcsCleared || scenario != DemoTransport.Scenario.CAR) return emptyList()
        return listOf(0x11 to 0x01)
    }

    fun clearDtcs() { dtcsCleared = true }

    class UdsRecord(val hi: Int, val lo: Int, val failureType: Int, val status: Int)

    /**
     * Only a few modules report anything; the rest answer with an empty list,
     * which is what a healthy module does.
     */
    fun udsDtcsFor(requestHeader: String): List<UdsRecord> {
        if (dtcsCleared) return emptyList()
        return when (requestHeader.uppercase()) {
            // Engine: confirmed + testFailed, with a plausible failure type.
            "7E0" -> listOf(
                UdsRecord(0x11, 0x36, 0x08, 0x09),
                UdsRecord(0x11, 0x01, 0x04, 0x08)
            )
            // Dash board: one confirmed code.
            "714" -> listOf(UdsRecord(0x00, 0x36, 0x00, 0x08))
            // ABS: pending only, not yet confirmed.
            "713" -> listOf(UdsRecord(0x11, 0x01, 0x02, 0x04))
            else -> emptyList()
        }
    }
}
