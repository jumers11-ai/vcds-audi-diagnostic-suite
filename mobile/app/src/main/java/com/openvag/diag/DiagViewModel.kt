package com.openvag.diag

import android.annotation.SuppressLint
import android.app.Application
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class ConnState { DISCONNECTED, CONNECTING, CONNECTED, ERROR }

data class DiagUiState(
    val conn: ConnState = ConnState.DISCONNECTED,
    val adapterLabel: String = "",
    val statusLine: String = "Not connected",
    val protocolOk: Boolean = false,
    val voltage: Double? = null,
    val vin: String? = null,
    val metrics: Map<String, ObdPids.Metric> = emptyMap(),
    val faults: List<DtcEntry> = emptyList(),
    val scanning: Boolean = false,
    val polling: Boolean = false,
    val brand: DtcDatabase.Brand = DtcDatabase.Brand.AUDI,
    val terminal: List<String> = emptyList(),
    val sessionPath: String = "",
    val demoScenario: DemoTransport.Scenario? = null
)

class DiagViewModel(app: Application) : AndroidViewModel(app) {

    private val _ui = MutableStateFlow(DiagUiState())
    val ui: StateFlow<DiagUiState> = _ui.asStateFlow()

    private val dtcDb = DtcDatabase.load(app)
    val modules: List<VagModule> = VagModules.load(app)
    private val log = SessionLog(app)

    private var transport: Transport? = null
    private var elm: Elm327? = null
    private var pollJob: Job? = null

    init {
        _ui.update { it.copy(sessionPath = log.path) }
    }

    @SuppressLint("MissingPermission")
    fun pairedDevices(): List<BluetoothDevice> = try {
        BluetoothAdapter.getDefaultAdapter()?.bondedDevices?.toList() ?: emptyList()
    } catch (e: SecurityException) {
        emptyList()
    }

    private fun term(line: String) {
        _ui.update { it.copy(terminal = (it.terminal + line).takeLast(400)) }
    }

    fun setBrand(b: DtcDatabase.Brand) = _ui.update { it.copy(brand = b) }

    fun connectBluetooth(device: BluetoothDevice) =
        connect(BluetoothTransport(device))

    fun connectWifi(host: String, port: Int) =
        connect(WifiTransport(host, port))

    /** Runs the whole session against the built-in simulator: no adapter, no car. */
    fun connectDemo(scenario: DemoTransport.Scenario) =
        connect(DemoTransport(scenario))

    private fun connect(t: Transport) {
        disconnect()
        _ui.update { it.copy(conn = ConnState.CONNECTING, statusLine = "Opening ${t.label}...") }
        viewModelScope.launch(Dispatchers.IO) {
            try {
                t.open()
                transport = t
                val e = Elm327(t)
                elm = e
                term("--- connected to ${t.label} ---")
                // Mark simulated sessions, so a log is never mistaken for real measurements.
                log.append(
                    "connect",
                    mapOf("adapter" to t.label, "simulated" to (t is DemoTransport))
                )

                val ok = e.initialize { cmd, resp ->
                    term("> $cmd")
                    if (resp.isNotEmpty()) term("  $resp")
                }
                val volts = runCatching { e.readVoltage() }.getOrNull()

                _ui.update {
                    it.copy(
                        conn = ConnState.CONNECTED,
                        adapterLabel = t.label,
                        protocolOk = ok,
                        voltage = volts,
                        demoScenario = (t as? DemoTransport)?.scenario,
                        statusLine = if (ok) "Adapter ready, bus responding"
                        else "Adapter ready, but no bus response (ignition off?)"
                    )
                }
                log.append("init", mapOf("protocolOk" to ok, "voltage" to volts))
            } catch (e: Exception) {
                term("!! ${e.message}")
                _ui.update {
                    it.copy(
                        conn = ConnState.ERROR,
                        statusLine = e.message ?: "Connection failed"
                    )
                }
            }
        }
    }

    fun disconnect() {
        pollJob?.cancel(); pollJob = null
        runCatching { transport?.close() }
        transport = null; elm = null
        _ui.update {
            it.copy(
                conn = ConnState.DISCONNECTED,
                statusLine = "Not connected",
                polling = false,
                metrics = emptyMap(),
                demoScenario = null
            )
        }
    }

    /** Polls the live PID set until stopped. */
    fun togglePolling() {
        if (_ui.value.polling) {
            pollJob?.cancel(); pollJob = null
            _ui.update { it.copy(polling = false) }
            return
        }
        val e = elm ?: return
        _ui.update { it.copy(polling = true) }
        pollJob = viewModelScope.launch(Dispatchers.IO) {
            while (_ui.value.polling) {
                for (pid in ObdPids.LIVE_PIDS) {
                    if (!_ui.value.polling) break
                    try {
                        val reply = e.send("01$pid", timeoutMs = 2_000)
                        if (reply.isNoData) continue
                        val decoded = ObdPids.parseMode01Response(pid, reply.lines)
                        if (decoded.isNotEmpty()) {
                            _ui.update { s ->
                                val m = LinkedHashMap(s.metrics)
                                decoded.forEach { (_, metric) -> m[metric.pid] = metric }
                                s.copy(metrics = m)
                            }
                            decoded.forEach { (ecu, metric) ->
                                log.append(
                                    "metric",
                                    mapOf(
                                        "ecu" to ecu, "pid" to metric.pid,
                                        "name" to metric.name, "value" to metric.value,
                                        "unit" to metric.unit
                                    )
                                )
                            }
                        }
                    } catch (ex: Exception) {
                        term("!! poll $pid: ${ex.message}")
                    }
                }
                runCatching { e.readVoltage() }.getOrNull()?.let { v ->
                    _ui.update { it.copy(voltage = v) }
                }
                delay(250)
            }
        }
    }

    /** Mode 03 + Mode 07 generic fault scan. */
    fun scanGenericFaults() {
        val e = elm ?: return
        viewModelScope.launch(Dispatchers.IO) {
            _ui.update { it.copy(scanning = true, statusLine = "Reading Mode 03 / 07...") }
            try {
                val found = LinkedHashMap<String, DtcEntry>()
                for (cmd in listOf("03", "07")) {
                    val r = e.send(cmd, timeoutMs = 6_000)
                    term("> $cmd")
                    r.lines.forEach { term("  $it") }
                    DtcDecoder.parseMode03(r.lines).forEach { found[it.code] = it }
                }
                publishFaults(found.values.toList(), "Mode 03/07")
            } catch (ex: Exception) {
                term("!! ${ex.message}")
                _ui.update { it.copy(statusLine = ex.message ?: "Scan failed") }
            } finally {
                _ui.update { it.copy(scanning = false) }
            }
        }
    }

    /** UDS 19 02 scan against one VAG module. */
    fun scanUdsModule(module: VagModule) {
        val e = elm ?: return
        viewModelScope.launch(Dispatchers.IO) {
            _ui.update { it.copy(scanning = true, statusLine = "UDS scan ${module.friendlyName}...") }
            try {
                e.setHeader(module.request)
                e.setReceiveFilter(module.response)
                term("> ATSH${module.request} / ATCRA${module.response}")
                // 0x19 0x02 0x08 = report DTCs with "confirmed" status bit set.
                val r = e.send("190208", timeoutMs = 8_000)
                term("> 19 02 08")
                r.lines.forEach { term("  $it") }

                DtcDecoder.negativeResponse(r.lines)?.let { term("  -> $it") }
                val found = DtcDecoder.parseUds1902(r.lines)
                publishFaults(found, "UDS ${module.friendlyName}")
            } catch (ex: Exception) {
                term("!! ${ex.message}")
                _ui.update { it.copy(statusLine = ex.message ?: "UDS scan failed") }
            } finally {
                runCatching { e.clearReceiveFilter() }
                _ui.update { it.copy(scanning = false) }
            }
        }
    }

    private fun publishFaults(raw: List<DtcEntry>, label: String) {
        val brand = _ui.value.brand
        val enriched = raw.map {
            it.copy(
                description = dtcDb.describe(it.code, brand),
                source = "${it.source} / ${dtcDb.sourceOf(it.code, brand)}"
            )
        }
        enriched.forEach {
            log.append(
                "dtc",
                mapOf(
                    "code" to it.code, "description" to it.description,
                    "ecu" to it.ecu, "status" to it.statusText
                )
            )
        }
        _ui.update {
            it.copy(
                faults = (it.faults + enriched).distinctBy { f -> f.code + (f.ecu ?: "") },
                statusLine = "$label: ${enriched.size} code(s)"
            )
        }
    }

    fun readVin() {
        val e = elm ?: return
        viewModelScope.launch(Dispatchers.IO) {
            try {
                val r = e.send("0902", timeoutMs = 6_000)
                term("> 09 02")
                r.lines.forEach { term("  $it") }
                // 09 02 comes back as ISO-TP: 49 02 01 then 17 VIN characters.
                val vin = IsoTp.reassemble(r.lines)
                    .asSequence()
                    .mapNotNull { msg ->
                        val i = msg.data.indexOfFirst { it == 0x49 }
                        if (i < 0 || i + 2 >= msg.data.size || msg.data[i + 1] != 0x02) null
                        else msg.data.drop(i + 3)
                            .filter { it in 0x20..0x7E }
                            .map { it.toChar() }
                            .joinToString("")
                            .uppercase()
                    }
                    .mapNotNull { Regex("[A-HJ-NPR-Z0-9]{17}").find(it)?.value }
                    .firstOrNull()
                _ui.update { it.copy(vin = vin ?: "not returned") }
                log.append("vin", mapOf("vin" to vin))
            } catch (ex: Exception) {
                term("!! ${ex.message}")
            }
        }
    }

    /**
     * Mode 04 clears stored codes AND readiness monitors. Destructive, so the UI
     * asks for confirmation before this is called.
     */
    fun clearFaults(onDone: (String) -> Unit) {
        val e = elm ?: return
        viewModelScope.launch(Dispatchers.IO) {
            val msg = try {
                val r = e.send("04", timeoutMs = 6_000)
                term("> 04")
                r.lines.forEach { term("  $it") }
                log.append("clear", mapOf("response" to r.lines.joinToString(" | ")))
                _ui.update { it.copy(faults = emptyList()) }
                if (r.isNoData) "ECU did not acknowledge the clear request"
                else "Codes cleared. Readiness monitors were reset too."
            } catch (ex: Exception) {
                "Clear failed: ${ex.message}"
            }
            withContext(Dispatchers.Main) { onDone(msg) }
        }
    }

    fun sendRaw(cmd: String) {
        val e = elm ?: return
        viewModelScope.launch(Dispatchers.IO) {
            try {
                term("> $cmd")
                e.send(cmd, timeoutMs = 6_000).lines.forEach { term("  $it") }
            } catch (ex: Exception) {
                term("!! ${ex.message}")
            }
        }
    }

    override fun onCleared() {
        disconnect()
        super.onCleared()
    }
}
