using WWDIAG.Core.Models;

namespace WWDIAG.Core.Abstractions;

/// <summary>
/// Everything the UI can ask of the diagnostic engine. The UI never talks CAN, K-line, UDS, KWP1281, OBD, serial, TCP
/// or ELM327 itself — it calls this interface, which is implemented by the JSON-RPC client (and by fakes in tests).
/// </summary>
public interface IEngineApi : IAsyncDisposable
{
    /// <summary>Log lines, connection/emulator state changes — everything that is not tied to a running operation.</summary>
    event EventHandler<EngineEvent>? EventReceived;

    /// <summary>Raised when the engine process dies or its output stream ends.</summary>
    event EventHandler<EngineError>? EngineFailed;

    Task<EngineHello> HelloAsync(CancellationToken ct = default);
    Task<CapabilityRegistry> GetCapabilitiesAsync(CancellationToken ct = default);

    Task<AdapterDefaults> GetAdapterDefaultsAsync(CancellationToken ct = default);
    Task<IReadOnlyList<SerialPortInfo>> GetSerialPortsAsync(CancellationToken ct = default);
    Task<ProbeResult> ProbeAsync(ConnectRequest request, CancellationToken ct = default);

    Task<IReadOnlyList<string>> GetEmulatorScenariosAsync(CancellationToken ct = default);
    Task<EmulatorStatus> GetEmulatorStatusAsync(CancellationToken ct = default);
    Task<EmulatorStatus> StartEmulatorAsync(string scenario, CancellationToken ct = default);
    Task<EmulatorStatus> StopEmulatorAsync(CancellationToken ct = default);

    Task<ConnectionInfo> OpenConnectionAsync(ConnectRequest request, IProgress<ProgressInfo>? progress, CancellationToken ct = default);
    Task<ConnectionInfo> GetConnectionStatusAsync(CancellationToken ct = default);
    Task CloseConnectionAsync(CancellationToken ct = default);

    Task<IdentifyResult> IdentifyAsync(IProgress<ProgressInfo>? progress, CancellationToken ct = default);
    Task<ScanResult> ScanAsync(ScanRequest request, IProgress<ProgressInfo>? progress, CancellationToken ct = default);

    /// <summary>Runs until <paramref name="ct"/> is cancelled; cancellation *stops* the run and still returns its result.</summary>
    Task<ScanResult> RunLiveAsync(LiveRequest request, IProgress<ProgressInfo>? progress, Action<LiveSample> onSample, CancellationToken ct = default);

    Task<DtcReadResult> ReadDtcsAsync(IProgress<ProgressInfo>? progress, CancellationToken ct = default);

    /// <summary>Step 1 of a write operation: obtain the summary and warnings the user must confirm.</summary>
    Task<ConfirmationRequest> RequestConfirmationAsync(string operation, CancellationToken ct = default);

    /// <summary>Step 2: run the write operation with the token from <see cref="RequestConfirmationAsync"/>.</summary>
    Task<DtcClearResult> ClearDtcsAsync(string confirmationToken, CancellationToken ct = default);

    Task<SessionList> ListSessionsAsync(CancellationToken ct = default);
    Task<SessionComparison> CompareSessionsAsync(string left, string right, CancellationToken ct = default);

    Task<IReadOnlyList<DtcText>> LookupDtcAsync(string code, CancellationToken ct = default);
    Task<IReadOnlyList<DtcText>> SearchDtcAsync(string query, string? source, int limit, CancellationToken ct = default);
    Task<IReadOnlyDictionary<string, DtcSourceStats>> GetDtcStatsAsync(CancellationToken ct = default);
    Task<IReadOnlyList<EcuAddress>> GetEcuAddressesAsync(string query, CancellationToken ct = default);
    Task<ProfilesResult> GetProfilesAsync(CancellationToken ct = default);

    Task<IReadOnlyList<LogEntry>> TailLogsAsync(int count, long minSeq, CancellationToken ct = default);
}
