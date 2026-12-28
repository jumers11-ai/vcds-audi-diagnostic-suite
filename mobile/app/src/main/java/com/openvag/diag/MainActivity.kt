package com.openvag.diag

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel

class MainActivity : ComponentActivity() {

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestBluetoothPermissions()
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(
                primary = Color(0xFF4FC3F7),
                background = Color(0xFF101418),
                surface = Color(0xFF171C22)
            )) {
                Surface(modifier = Modifier.fillMaxSize()) { DiagApp() }
            }
        }
    }

    private fun requestBluetoothPermissions() {
        val perms = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(Manifest.permission.BLUETOOTH_CONNECT, Manifest.permission.BLUETOOTH_SCAN)
        } else {
            arrayOf(Manifest.permission.BLUETOOTH, Manifest.permission.BLUETOOTH_ADMIN)
        }
        permissionLauncher.launch(perms)
    }
}

private enum class Tab(val title: String) {
    CONNECT("Connect"), LIVE("Live"), FAULTS("Faults"), MODULES("Modules"), TERMINAL("Terminal")
}

@Composable
fun DiagApp(vm: DiagViewModel = viewModel()) {
    val ui by vm.ui.collectAsState()
    var tab by remember { mutableStateOf(Tab.CONNECT) }

    Column(Modifier.fillMaxSize()) {
        TopBar(ui)
        TabRow(selectedTabIndex = tab.ordinal) {
            Tab.entries.forEach { t ->
                androidx.compose.material3.Tab(
                    selected = tab == t,
                    onClick = { tab = t },
                    text = { Text(t.title, fontSize = 12.sp) }
                )
            }
        }
        Box(Modifier.weight(1f)) {
            when (tab) {
                Tab.CONNECT -> ConnectScreen(vm, ui)
                Tab.LIVE -> LiveScreen(vm, ui)
                Tab.FAULTS -> FaultsScreen(vm, ui)
                Tab.MODULES -> ModulesScreen(vm, ui)
                Tab.TERMINAL -> TerminalScreen(vm, ui)
            }
        }
    }
}

@Composable
private fun TopBar(ui: DiagUiState) {
    val dotColor = when (ui.conn) {
        ConnState.CONNECTED -> if (ui.protocolOk) Color(0xFF66BB6A) else Color(0xFFFFB74D)
        ConnState.CONNECTING -> Color(0xFFFFB74D)
        ConnState.ERROR -> Color(0xFFE57373)
        ConnState.DISCONNECTED -> Color(0xFF78909C)
    }
    Column(Modifier.fillMaxWidth().padding(16.dp, 14.dp, 16.dp, 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(10.dp).background(dotColor, RoundedCornerShape(5.dp)))
            Spacer(Modifier.width(8.dp))
            Text("Open VAG Diag", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
            Spacer(Modifier.weight(1f))
            ui.voltage?.let { Text("%.1f V".format(it), fontSize = 14.sp, color = dotColor) }
        }
        ui.demoScenario?.let { sc ->
            Spacer(Modifier.height(6.dp))
            Surface(
                color = Color(0xFF3E2723),
                shape = RoundedCornerShape(6.dp)
            ) {
                Text(
                    "SIMULATION \u2014 scenario \"${sc.label}\". No adapter, no vehicle; all values are generated.",
                    fontSize = 10.sp,
                    color = Color(0xFFFFCC80),
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 5.dp)
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        Text(
            ui.statusLine,
            fontSize = 12.sp,
            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.7f),
            maxLines = 2,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@SuppressLint("MissingPermission")
@Composable
private fun ConnectScreen(vm: DiagViewModel, ui: DiagUiState) {
    var host by remember { mutableStateOf("192.168.0.10") }
    var port by remember { mutableStateOf("35000") }
    var devices by remember { mutableStateOf(emptyList<BluetoothDevice>()) }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {

        SectionTitle("Demo mode (no hardware)")
        Text(
            "Runs the whole app against a built-in ELM327 simulator \u2014 the on-device " +
                "counterpart of `wwdiag emulator`. Values are generated, not measured.",
            fontSize = 11.sp, color = Color(0xFF90A4AE)
        )
        Spacer(Modifier.height(8.dp))
        DemoTransport.Scenario.entries.forEach { sc ->
            OutlinedButton(
                onClick = { vm.connectDemo(sc) },
                enabled = ui.conn != ConnState.CONNECTING,
                modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp)
            ) {
                Column(Modifier.fillMaxWidth()) {
                    Text(sc.label, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    Text(sc.description, fontSize = 10.sp, color = Color(0xFF90A4AE))
                }
            }
        }

        Spacer(Modifier.height(24.dp))
        SectionTitle("Vehicle brand")
        Row {
            DtcDatabase.Brand.entries.forEach { b ->
                FilterChip(
                    selected = ui.brand == b,
                    onClick = { vm.setBrand(b) },
                    label = { Text(b.name) },
                    modifier = Modifier.padding(end = 8.dp)
                )
            }
        }

        Spacer(Modifier.height(20.dp))
        SectionTitle("Wi-Fi ELM327")
        Text(
            "Join the adapter's Wi-Fi first and turn off any VPN.",
            fontSize = 11.sp, color = Color(0xFF90A4AE)
        )
        Spacer(Modifier.height(8.dp))
        Row {
            OutlinedTextField(
                value = host, onValueChange = { host = it },
                label = { Text("Host") }, singleLine = true,
                modifier = Modifier.weight(2f)
            )
            Spacer(Modifier.width(8.dp))
            OutlinedTextField(
                value = port, onValueChange = { port = it.filter(Char::isDigit) },
                label = { Text("Port") }, singleLine = true,
                modifier = Modifier.weight(1f)
            )
        }
        Spacer(Modifier.height(8.dp))
        Button(
            onClick = { vm.connectWifi(host.trim(), port.toIntOrNull() ?: 35000) },
            enabled = ui.conn != ConnState.CONNECTING,
            modifier = Modifier.fillMaxWidth()
        ) { Text("Connect over Wi-Fi") }

        Spacer(Modifier.height(24.dp))
        SectionTitle("Bluetooth ELM327")
        Text(
            "Pair the adapter in Android settings first, then pick it here.",
            fontSize = 11.sp, color = Color(0xFF90A4AE)
        )
        Spacer(Modifier.height(8.dp))
        OutlinedButton(
            onClick = { devices = vm.pairedDevices() },
            modifier = Modifier.fillMaxWidth()
        ) { Text("List paired devices") }

        devices.forEach { d ->
            ListItem(
                headlineContent = { Text(d.name ?: "(no name)") },
                supportingContent = { Text(d.address, fontSize = 11.sp) },
                trailingContent = {
                    TextButton(onClick = { vm.connectBluetooth(d) }) { Text("Connect") }
                }
            )
            HorizontalDivider()
        }

        Spacer(Modifier.height(24.dp))
        if (ui.conn == ConnState.CONNECTED) {
            OutlinedButton(onClick = { vm.disconnect() }, modifier = Modifier.fillMaxWidth()) {
                Text("Disconnect")
            }
            Spacer(Modifier.height(8.dp))
            Text("Adapter: ${ui.adapterLabel}", fontSize = 12.sp)
            ui.vin?.let { Text("VIN: $it", fontSize = 12.sp) }
        }

        Spacer(Modifier.height(20.dp))
        Text(
            "Session log: ${ui.sessionPath}",
            fontSize = 10.sp, color = Color(0xFF607D8B)
        )
        Spacer(Modifier.height(8.dp))
        Text(
            "Logs stay in app-private storage. Nothing is uploaded.",
            fontSize = 10.sp, color = Color(0xFF607D8B)
        )
    }
}

@Composable
private fun LiveScreen(vm: DiagViewModel, ui: DiagUiState) {
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Row {
            Button(
                onClick = { vm.togglePolling() },
                enabled = ui.conn == ConnState.CONNECTED,
                modifier = Modifier.weight(1f)
            ) { Text(if (ui.polling) "Stop polling" else "Start polling") }
            Spacer(Modifier.width(8.dp))
            OutlinedButton(
                onClick = { vm.readVin() },
                enabled = ui.conn == ConnState.CONNECTED
            ) { Text("Read VIN") }
        }
        Spacer(Modifier.height(16.dp))

        if (ui.metrics.isEmpty()) {
            EmptyHint(
                if (ui.conn != ConnState.CONNECTED) "Connect an adapter first."
                else "Press Start polling. Values appear as the ECU answers each PID."
            )
        } else {
            LazyColumn {
                items(ui.metrics.values.toList()) { m ->
                    Card(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Row(
                            Modifier.fillMaxWidth().padding(14.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text(m.name, fontSize = 13.sp)
                                Text("PID 01${m.pid}", fontSize = 10.sp, color = Color(0xFF78909C))
                            }
                            Text(
                                m.display,
                                fontSize = 18.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = MaterialTheme.colorScheme.primary
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun FaultsScreen(vm: DiagViewModel, ui: DiagUiState) {
    var confirmClear by remember { mutableStateOf(false) }
    var snack by remember { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Row {
            Button(
                onClick = { vm.scanGenericFaults() },
                enabled = ui.conn == ConnState.CONNECTED && !ui.scanning,
                modifier = Modifier.weight(1f)
            ) { Text("Scan (Mode 03/07)") }
            Spacer(Modifier.width(8.dp))
            OutlinedButton(
                onClick = { confirmClear = true },
                enabled = ui.conn == ConnState.CONNECTED && ui.faults.isNotEmpty()
            ) { Text("Clear") }
        }
        if (ui.scanning) {
            Spacer(Modifier.height(8.dp))
            LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        Spacer(Modifier.height(16.dp))

        if (ui.faults.isEmpty()) {
            EmptyHint("No stored codes read yet. Scan generic codes here, or scan a specific module on the Modules tab.")
        } else {
            LazyColumn {
                items(ui.faults) { f ->
                    Card(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Column(Modifier.padding(14.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text(
                                    f.code,
                                    fontWeight = FontWeight.Bold,
                                    fontFamily = FontFamily.Monospace,
                                    color = Color(0xFFE57373)
                                )
                                Spacer(Modifier.weight(1f))
                                f.ecu?.let { Text(it, fontSize = 10.sp, color = Color(0xFF78909C)) }
                            }
                            Spacer(Modifier.height(4.dp))
                            Text(f.description, fontSize = 13.sp)
                            f.statusText?.let {
                                Spacer(Modifier.height(4.dp))
                                Text("Status: $it", fontSize = 10.sp, color = Color(0xFFFFB74D))
                            }
                            Spacer(Modifier.height(4.dp))
                            Text(f.source, fontSize = 10.sp, color = Color(0xFF607D8B))
                        }
                    }
                }
            }
        }
    }

    if (confirmClear) {
        AlertDialog(
            onDismissRequest = { confirmClear = false },
            title = { Text("Clear fault codes?") },
            text = {
                Text(
                    "Mode 04 erases stored codes and also resets readiness monitors and freeze-frame data. " +
                        "Diagnose the fault before clearing it, or the cause stays and the evidence is gone."
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmClear = false
                    vm.clearFaults { snack = it }
                }) { Text("Clear codes") }
            },
            dismissButton = {
                TextButton(onClick = { confirmClear = false }) { Text("Cancel") }
            }
        )
    }

    snack?.let {
        AlertDialog(
            onDismissRequest = { snack = null },
            title = { Text("Result") },
            text = { Text(it) },
            confirmButton = { TextButton(onClick = { snack = null }) { Text("OK") } }
        )
    }
}

@Composable
private fun ModulesScreen(vm: DiagViewModel, ui: DiagUiState) {
    var query by remember { mutableStateOf("") }
    val filtered = remember(query, vm.modules) {
        if (query.isBlank()) vm.modules
        else vm.modules.filter {
            it.name.contains(query, true) || it.request.contains(query, true)
        }
    }

    Column(Modifier.fillMaxSize().padding(16.dp)) {
        OutlinedTextField(
            value = query, onValueChange = { query = it },
            label = { Text("Filter modules (${vm.modules.size})") },
            singleLine = true, modifier = Modifier.fillMaxWidth()
        )
        Spacer(Modifier.height(12.dp))
        if (vm.modules.isEmpty()) {
            EmptyHint("Module table could not be loaded from assets.")
        } else {
            LazyColumn {
                items(filtered) { m ->
                    ListItem(
                        headlineContent = { Text(m.friendlyName, fontSize = 14.sp) },
                        supportingContent = {
                            Text(
                                "req ${m.requestAll}  ->  resp ${m.responseAll}",
                                fontSize = 11.sp,
                                fontFamily = FontFamily.Monospace
                            )
                        },
                        trailingContent = {
                            TextButton(
                                onClick = { vm.scanUdsModule(m) },
                                enabled = ui.conn == ConnState.CONNECTED && !ui.scanning
                            ) { Text("Scan") }
                        }
                    )
                    HorizontalDivider()
                }
            }
        }
    }
}

@Composable
private fun TerminalScreen(vm: DiagViewModel, ui: DiagUiState) {
    var cmd by remember { mutableStateOf("") }
    val listState = rememberLazyListState()

    LaunchedEffect(ui.terminal.size) {
        if (ui.terminal.isNotEmpty()) listState.animateScrollToItem(ui.terminal.size - 1)
    }

    Column(Modifier.fillMaxSize().padding(16.dp)) {
        LazyColumn(state = listState, modifier = Modifier.weight(1f)) {
            items(ui.terminal) { line ->
                Text(
                    line,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 11.sp,
                    color = when {
                        line.startsWith("!!") -> Color(0xFFE57373)
                        line.startsWith(">") -> Color(0xFF4FC3F7)
                        else -> Color(0xFFB0BEC5)
                    }
                )
            }
        }
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = cmd, onValueChange = { cmd = it },
                label = { Text("Raw command, e.g. ATI or 0100") },
                singleLine = true, modifier = Modifier.weight(1f)
            )
            Spacer(Modifier.width(8.dp))
            Button(
                onClick = {
                    if (cmd.isNotBlank()) { vm.sendRaw(cmd.trim().uppercase()); cmd = "" }
                },
                enabled = ui.conn == ConnState.CONNECTED
            ) { Text("Send") }
        }
        Spacer(Modifier.height(6.dp))
        Text(
            "Raw commands go straight to the ECU. Do not send coding or write commands you have not verified.",
            fontSize = 10.sp, color = Color(0xFFFFB74D)
        )
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
}

@Composable
private fun EmptyHint(text: String) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Text(
            text,
            fontSize = 13.sp,
            color = Color(0xFF78909C),
            modifier = Modifier.padding(24.dp)
        )
    }
}
