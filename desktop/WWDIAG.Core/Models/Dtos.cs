using System.Text.Json;

namespace WWDIAG.Core.Models;

// Data transfer objects for the engine's JSON-RPC results. Property names map to snake_case JSON
// (see EngineJson.Options); every property has a default so partial replies never throw.

public sealed class EngineHello
{
    public string Name { get; set; } = "";
    public string Version { get; set; } = "";
    public int ProtocolVersion { get; set; }
    public string Python { get; set; } = "";
    public string Platform { get; set; } = "";
    public string Home { get; set; } = "";
    public string SessionsDir { get; set; } = "";
    public List<string> Methods { get; set; } = new();
}

public sealed class AdapterDefaults
{
    public List<string> Hosts { get; set; } = new();
    public List<int> Ports { get; set; } = new();
    public int Baud { get; set; } = 38400;
    public List<string> Protocols { get; set; } = new();
}

public sealed class SerialPortInfo
{
    public string Device { get; set; } = "";
    public string Description { get; set; } = "";
    public string Hwid { get; set; } = "";
}

public sealed class SerialPortList
{
    public List<SerialPortInfo> Ports { get; set; } = new();
}

public sealed class ProbeResult
{
    public bool Reachable { get; set; }
    public string Target { get; set; } = "";
    public string Reply { get; set; } = "";
}

public sealed class ConnectRequest
{
    /// <summary>"tcp" or "serial".</summary>
    public string Kind { get; set; } = "tcp";
    public string Host { get; set; } = "";
    public int Port { get; set; } = 35000;
    public string SerialPort { get; set; } = "";
    public int Baud { get; set; } = 38400;
    public string Protocol { get; set; } = "auto";
    public bool ProbeEcu { get; set; } = true;
}

public sealed class ConnectionInfo
{
    public bool Connected { get; set; }
    public string ConnectionId { get; set; } = "";
    public string Kind { get; set; } = "";
    public string Target { get; set; } = "";
    public string AdapterReply { get; set; } = "";
    public string? ProtocolUsed { get; set; }
    public bool EcuConnected { get; set; }
    public bool Simulator { get; set; }
    public List<string> Warnings { get; set; } = new();
}

public sealed class EmulatorStatus
{
    public bool Running { get; set; }
    public string Host { get; set; } = "";
    public int? Port { get; set; }
    public string Scenario { get; set; } = "";
    public int? Pid { get; set; }
}

public sealed class EmulatorScenarios
{
    public List<string> Scenarios { get; set; } = new();
}

public sealed class ScanRequest
{
    public string Vehicle { get; set; } = "generic_obd2";
    public string Label { get; set; } = "unspecified";
    public string State { get; set; } = "ignition_on";
    public string Note { get; set; } = "";
    public string Protocol { get; set; } = "auto";
}

public sealed class LiveRequest
{
    public string Vehicle { get; set; } = "generic_obd2";
    public List<string> Pids { get; set; } = new();
    public double Interval { get; set; } = 1.0;
    public string Label { get; set; } = "live";
    public string State { get; set; } = "engine_running";
    public string Note { get; set; } = "";
}

/// <summary>Outcome of a scan or live run (also used for the summary of a stored session).</summary>
public sealed class ScanResult
{
    public string SessionId { get; set; } = "";
    public bool Success { get; set; }
    public bool EcuConnected { get; set; }
    public string? ProtocolUsed { get; set; }
    public string? Vin { get; set; }
    public Dictionary<string, JsonElement> VehicleInfo { get; set; } = new();
    public List<string> DtcAll { get; set; } = new();
    public int SupportedPidsMode01 { get; set; }
    public int Commands { get; set; }
    public int Samples { get; set; }
    public Dictionary<string, string> Files { get; set; } = new();
    public bool Simulator { get; set; }
    public string? Error { get; set; }
    public EngineError? Problem { get; set; }
}

public sealed class IdentifyResult
{
    public string? Vin { get; set; }
    public Dictionary<string, JsonElement> Info { get; set; } = new();
    public bool Simulator { get; set; }
}

public sealed class ProgressInfo
{
    public string OpId { get; set; } = "";
    public string Kind { get; set; } = "";
    public string Phase { get; set; } = "";
    public int PhaseIndex { get; set; }
    public int PhaseCount { get; set; }
    public int Step { get; set; }
    public string Message { get; set; } = "";

    /// <summary>0..1 for a determinate progress bar; -1 when unknown.</summary>
    public double Fraction => PhaseCount <= 0 ? -1 : Math.Clamp((double)PhaseIndex / PhaseCount, 0, 1);
}

public sealed class LiveSample
{
    public int N { get; set; }
    public string T { get; set; } = "";
    public double ElapsedS { get; set; }
    public int CycleMs { get; set; }
    public Dictionary<string, JsonElement> Metrics { get; set; } = new();
}

public sealed class DtcText
{
    public string Code { get; set; } = "";
    public string Text { get; set; } = "";
    public string Source { get; set; } = "";
    public string SourceLabel { get; set; } = "";
}

public sealed class DtcEntry
{
    public string Code { get; set; } = "";
    public string Kind { get; set; } = "";
    public string Ecu { get; set; } = "";
    public string? EcuName { get; set; }
    public List<DtcText> Texts { get; set; } = new();
}

public sealed class DtcReadResult
{
    public List<DtcEntry> Entries { get; set; } = new();
    public int Total { get; set; }
    public List<string> UniqueCodes { get; set; } = new();
    public bool Simulator { get; set; }
}

public sealed class DtcRefusal
{
    public string Ecu { get; set; } = "";
    public string? Nrc { get; set; }
}

public sealed class DtcClearResult
{
    public bool Cleared { get; set; }
    public List<string> Ecus { get; set; } = new();
    public List<DtcRefusal> Refused { get; set; } = new();
    public bool Simulator { get; set; }
}

public sealed class ConfirmationRequest
{
    public string Token { get; set; } = "";
    public string Operation { get; set; } = "";
    public string Safety { get; set; } = "write";
    public string Summary { get; set; } = "";
    public List<string> Warnings { get; set; } = new();
    public double ExpiresIn { get; set; }
}

public sealed class SessionSummary
{
    public string SessionId { get; set; } = "";
    public string? StartedAt { get; set; }
    public string? FinishedAt { get; set; }
    public string? Vehicle { get; set; }
    public string? VehicleId { get; set; }
    public string? Label { get; set; }
    public string? State { get; set; }
    public bool? EcuConnected { get; set; }
    public bool? Success { get; set; }
    public string? Vin { get; set; }
    public int DtcCount { get; set; }
    public double? Rpm { get; set; }
    public double? CoolantC { get; set; }
    public string? Path { get; set; }
}

public sealed class SessionList
{
    public List<SessionSummary> Sessions { get; set; } = new();
    public string Directory { get; set; } = "";
}

public sealed class MetricChange
{
    public JsonElement? Left { get; set; }
    public JsonElement? Right { get; set; }
    public double? Delta { get; set; }
    public bool Changed { get; set; }
}

public sealed class DtcDiff
{
    public bool Unchanged { get; set; }
    public int Count { get; set; }
    public List<string> OnlyLeft { get; set; } = new();
    public List<string> OnlyRight { get; set; } = new();
}

public sealed class SessionComparison
{
    public string Left { get; set; } = "";
    public string Right { get; set; } = "";
    public List<string?> Vehicle { get; set; } = new();
    public List<string?> State { get; set; } = new();
    public List<string?> Label { get; set; } = new();
    public Dictionary<string, Dictionary<string, MetricChange>> Ecus { get; set; } = new();
    public DtcDiff Dtc { get; set; } = new();
}

public sealed class DtcLookupResult
{
    public string Code { get; set; } = "";
    public List<DtcText> Texts { get; set; } = new();
}

public sealed class DtcSearchResult
{
    public List<DtcText> Results { get; set; } = new();
}

public sealed class DtcSourceStats
{
    public int Entries { get; set; }
    public string Label { get; set; } = "";
    public bool Available { get; set; }
}

public sealed class DtcStats
{
    public Dictionary<string, DtcSourceStats> Sources { get; set; } = new();
}

public sealed class EcuAddress
{
    public string Name { get; set; } = "";
    public List<string> RequestIds { get; set; } = new();
    public List<string> ResponseIds { get; set; } = new();
}

public sealed class EcuAddressList
{
    public List<EcuAddress> Ecus { get; set; } = new();
}

public sealed class VehicleProfileInfo
{
    public string Id { get; set; } = "";
    public string DisplayName { get; set; } = "";
    public string Make { get; set; } = "";
    public string Model { get; set; } = "";
    public int? Year { get; set; }
    public List<string> LivePids { get; set; } = new();
    public List<string> ExpectedEcus { get; set; } = new();
    public List<string> Notes { get; set; } = new();
}

public sealed class ProfilesResult
{
    public string Default { get; set; } = "generic_obd2";
    public List<VehicleProfileInfo> Profiles { get; set; } = new();
}

public sealed class LogEntry
{
    public long Seq { get; set; }
    public string Ts { get; set; } = "";
    public string Level { get; set; } = "";
    public string Action { get; set; } = "";
    public string? Detail { get; set; }
}

public sealed class LogTail
{
    public List<LogEntry> Entries { get; set; } = new();
}
