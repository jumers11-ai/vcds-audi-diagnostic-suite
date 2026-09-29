using System.Collections.Concurrent;
using System.Text.Json;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Infrastructure;

/// <summary>
/// <see cref="IEngineApi"/> over JSON-RPC. Long-running engine operations return an operation id immediately and
/// finish through <c>operation.finished</c>; this class turns that into ordinary awaitable calls with progress
/// reporting and cancellation. Events can arrive before the reply that names their operation, so they are buffered
/// per operation id until the caller attaches.
/// </summary>
public sealed class EngineClient : IEngineApi
{
    private readonly JsonRpcClient _rpc;
    private readonly IAsyncDisposable? _owner;
    private readonly ConcurrentDictionary<string, OperationTracker> _operations = new();

    public EngineClient(JsonRpcClient rpc, IAsyncDisposable? owner = null)
    {
        _rpc = rpc;
        _owner = owner;
        _rpc.NotificationReceived += OnNotification;
        _rpc.Closed += OnClosed;
    }

    public event EventHandler<EngineEvent>? EventReceived;
    public event EventHandler<EngineError>? EngineFailed;

    // ------------------------------------------------------------------ plumbing
    private void OnNotification(JsonElement parameters)
    {
        var engineEvent = new EngineEvent(parameters);
        if (engineEvent.OpId != null && engineEvent.Type.StartsWith("operation.", StringComparison.Ordinal))
        {
            _operations.GetOrAdd(engineEvent.OpId, id => new OperationTracker()).Push(engineEvent);
        }

        EventReceived?.Invoke(this, engineEvent);
    }

    private void OnClosed()
    {
        foreach (var tracker in _operations.Values)
        {
            tracker.Finished.TrySetException(JsonRpcClient.EngineGone());
        }

        var error = JsonRpcClient.EngineGone().Error;
        EngineFailed?.Invoke(this, error);
    }

    private async Task<T> CallAsync<T>(string method, IDictionary<string, object?>? parameters, CancellationToken ct)
    {
        var element = await _rpc.CallAsync(method, parameters, ct).ConfigureAwait(false);
        var value = EngineJson.Deserialize<T>(element);
        if (value == null)
        {
            throw new EngineException(EngineError.Local("E_PROTOCOL", "Unexpected engine reply", "The reply to '" + method + "' was empty.",
                "The engine returned no data.", "Update the desktop app and the engine so their versions match."));
        }

        return value;
    }

    private async Task<T> RunOperationAsync<T>(string method, IDictionary<string, object?>? parameters, IProgress<ProgressInfo>? progress,
        Action<LiveSample>? onSample, CancellationToken ct)
    {
        var started = await _rpc.CallAsync(method, parameters, ct).ConfigureAwait(false);
        var opId = started.GetProperty("op_id").GetString() ?? "";
        var tracker = _operations.GetOrAdd(opId, id => new OperationTracker());
        tracker.Attach(progress, onSample);

        using var cancelRegistration = ct.Register(() => { _ = CancelRemoteAsync(opId); });
        EngineEvent finished;
        try
        {
            finished = await tracker.Finished.Task.ConfigureAwait(false);
        }
        finally
        {
            _operations.TryRemove(opId, out _);
        }

        var status = finished.Raw.TryGetProperty("status", out var s) ? s.GetString() : "failed";
        if (status == "finished")
        {
            if (finished.Raw.TryGetProperty("result", out var result) && result.ValueKind != JsonValueKind.Null)
            {
                var value = EngineJson.Deserialize<T>(result);
                if (value != null)
                {
                    return value;
                }
            }

            throw new EngineException(EngineError.Local("E_PROTOCOL", "Unexpected engine reply", "'" + method + "' finished without a result.",
                "The engine returned no data.", "Update the desktop app and the engine so their versions match."));
        }

        if (status == "cancelled")
        {
            throw new OperationCanceledException("The operation was cancelled.");
        }

        EngineError? error = null;
        if (finished.Raw.TryGetProperty("error", out var e) && e.ValueKind == JsonValueKind.Object)
        {
            error = EngineJson.Deserialize<EngineError>(e);
        }

        throw new EngineException(error ?? EngineError.Local("E_INTERNAL", "The operation failed", method, "No details were reported.",
            "Open the Logs page."));
    }

    private async Task CancelRemoteAsync(string opId)
    {
        try
        {
            await _rpc.CallAsync("operation.cancel", new Dictionary<string, object?> { ["op_id"] = opId }).ConfigureAwait(false);
        }
        catch
        {
            // the operation may already be over, or the engine gone; nothing to do
        }
    }

    private static Dictionary<string, object?> ConnectParams(ConnectRequest request)
    {
        var p = new Dictionary<string, object?>
        {
            ["protocol"] = request.Protocol,
            ["probe_ecu"] = request.ProbeEcu,
        };
        if (request.Kind == "serial")
        {
            p["kind"] = "serial";
            p["port"] = request.SerialPort;
            p["baud"] = request.Baud;
        }
        else
        {
            p["kind"] = "tcp";
            p["host"] = request.Host;
            p["port"] = request.Port;
        }

        return p;
    }

    // ------------------------------------------------------------------ system
    public Task<EngineHello> HelloAsync(CancellationToken ct = default) => CallAsync<EngineHello>("system.hello", null, ct);

    public async Task<CapabilityRegistry> GetCapabilitiesAsync(CancellationToken ct = default)
    {
        var element = await _rpc.CallAsync("system.capabilities", null, ct).ConfigureAwait(false);
        return CapabilityRegistry.FromJson(element.GetRawText());
    }

    // ------------------------------------------------------------------ adapters
    public Task<AdapterDefaults> GetAdapterDefaultsAsync(CancellationToken ct = default) => CallAsync<AdapterDefaults>("adapters.defaults", null, ct);

    public async Task<IReadOnlyList<SerialPortInfo>> GetSerialPortsAsync(CancellationToken ct = default)
    {
        var list = await CallAsync<SerialPortList>("adapters.serial_ports", null, ct).ConfigureAwait(false);
        return list.Ports;
    }

    public Task<ProbeResult> ProbeAsync(ConnectRequest request, CancellationToken ct = default) =>
        CallAsync<ProbeResult>("adapters.probe", ConnectParams(request), ct);

    // ------------------------------------------------------------------ simulator
    public async Task<IReadOnlyList<string>> GetEmulatorScenariosAsync(CancellationToken ct = default)
    {
        var scenarios = await CallAsync<EmulatorScenarios>("emulator.scenarios", null, ct).ConfigureAwait(false);
        return scenarios.Scenarios;
    }

    public Task<EmulatorStatus> GetEmulatorStatusAsync(CancellationToken ct = default) => CallAsync<EmulatorStatus>("emulator.status", null, ct);

    public Task<EmulatorStatus> StartEmulatorAsync(string scenario, CancellationToken ct = default) =>
        CallAsync<EmulatorStatus>("emulator.start", new Dictionary<string, object?> { ["scenario"] = scenario }, ct);

    public Task<EmulatorStatus> StopEmulatorAsync(CancellationToken ct = default) => CallAsync<EmulatorStatus>("emulator.stop", null, ct);

    // ------------------------------------------------------------------ connection
    public Task<ConnectionInfo> OpenConnectionAsync(ConnectRequest request, IProgress<ProgressInfo>? progress, CancellationToken ct = default) =>
        RunOperationAsync<ConnectionInfo>("connection.open", ConnectParams(request), progress, null, ct);

    public Task<ConnectionInfo> GetConnectionStatusAsync(CancellationToken ct = default) => CallAsync<ConnectionInfo>("connection.status", null, ct);

    public async Task CloseConnectionAsync(CancellationToken ct = default)
    {
        await _rpc.CallAsync("connection.close", null, ct).ConfigureAwait(false);
    }

    // ------------------------------------------------------------------ operations
    public Task<IdentifyResult> IdentifyAsync(IProgress<ProgressInfo>? progress, CancellationToken ct = default) =>
        RunOperationAsync<IdentifyResult>("obd.identify", null, progress, null, ct);

    public Task<ScanResult> ScanAsync(ScanRequest request, IProgress<ProgressInfo>? progress, CancellationToken ct = default)
    {
        var p = new Dictionary<string, object?>
        {
            ["vehicle"] = request.Vehicle,
            ["label"] = request.Label,
            ["state"] = request.State,
            ["note"] = request.Note,
            ["protocol"] = request.Protocol,
        };
        return RunOperationAsync<ScanResult>("obd.scan.start", p, progress, null, ct);
    }

    public async Task<ScanResult> RunLiveAsync(LiveRequest request, IProgress<ProgressInfo>? progress, Action<LiveSample> onSample,
        CancellationToken ct = default)
    {
        var p = new Dictionary<string, object?>
        {
            ["vehicle"] = request.Vehicle,
            ["pids"] = request.Pids,
            ["interval"] = request.Interval,
            ["label"] = request.Label,
            ["state"] = request.State,
            ["note"] = request.Note,
        };
        var started = await _rpc.CallAsync("obd.live.start", p, CancellationToken.None).ConfigureAwait(false);
        var opId = started.GetProperty("op_id").GetString() ?? "";
        var tracker = _operations.GetOrAdd(opId, id => new OperationTracker());
        tracker.Attach(progress, onSample);

        // For a live run, cancelling means "stop": the engine ends the loop, writes the session and returns normally.
        using var stopRegistration = ct.Register(() => { _ = CancelRemoteAsync(opId); });
        EngineEvent finished;
        try
        {
            finished = await tracker.Finished.Task.ConfigureAwait(false);
        }
        finally
        {
            _operations.TryRemove(opId, out _);
        }

        return ReadFinished<ScanResult>(finished, "obd.live.start");
    }

    private static T ReadFinished<T>(EngineEvent finished, string method)
    {
        var status = finished.Raw.TryGetProperty("status", out var s) ? s.GetString() : "failed";
        if (status == "finished" && finished.Raw.TryGetProperty("result", out var result))
        {
            var value = EngineJson.Deserialize<T>(result);
            if (value != null)
            {
                return value;
            }
        }

        if (status == "cancelled")
        {
            throw new OperationCanceledException("The operation was cancelled.");
        }

        EngineError? error = null;
        if (finished.Raw.TryGetProperty("error", out var e) && e.ValueKind == JsonValueKind.Object)
        {
            error = EngineJson.Deserialize<EngineError>(e);
        }

        throw new EngineException(error ?? EngineError.Local("E_INTERNAL", "The operation failed", method, "No details were reported.",
            "Open the Logs page."));
    }

    public Task<DtcReadResult> ReadDtcsAsync(IProgress<ProgressInfo>? progress, CancellationToken ct = default) =>
        RunOperationAsync<DtcReadResult>("obd.dtc.read", null, progress, null, ct);

    public Task<ConfirmationRequest> RequestConfirmationAsync(string operation, CancellationToken ct = default) =>
        CallAsync<ConfirmationRequest>("safety.request", new Dictionary<string, object?> { ["operation"] = operation }, ct);

    public Task<DtcClearResult> ClearDtcsAsync(string confirmationToken, CancellationToken ct = default) =>
        RunOperationAsync<DtcClearResult>("obd.dtc.clear", new Dictionary<string, object?> { ["confirmation_token"] = confirmationToken }, null, null, ct);

    // ------------------------------------------------------------------ sessions
    public Task<SessionList> ListSessionsAsync(CancellationToken ct = default) => CallAsync<SessionList>("sessions.list", null, ct);

    public Task<SessionComparison> CompareSessionsAsync(string left, string right, CancellationToken ct = default) =>
        CallAsync<SessionComparison>("sessions.compare", new Dictionary<string, object?> { ["left"] = left, ["right"] = right }, ct);

    // ------------------------------------------------------------------ reference data
    public async Task<IReadOnlyList<DtcText>> LookupDtcAsync(string code, CancellationToken ct = default)
    {
        var result = await CallAsync<DtcLookupResult>("data.dtc.lookup", new Dictionary<string, object?> { ["code"] = code }, ct).ConfigureAwait(false);
        return result.Texts;
    }

    public async Task<IReadOnlyList<DtcText>> SearchDtcAsync(string query, string? source, int limit, CancellationToken ct = default)
    {
        var p = new Dictionary<string, object?> { ["query"] = query, ["limit"] = limit };
        if (!string.IsNullOrEmpty(source))
        {
            p["source"] = source;
        }

        var result = await CallAsync<DtcSearchResult>("data.dtc.search", p, ct).ConfigureAwait(false);
        return result.Results;
    }

    public async Task<IReadOnlyDictionary<string, DtcSourceStats>> GetDtcStatsAsync(CancellationToken ct = default)
    {
        var stats = await CallAsync<DtcStats>("data.dtc.stats", null, ct).ConfigureAwait(false);
        return stats.Sources;
    }

    public async Task<IReadOnlyList<EcuAddress>> GetEcuAddressesAsync(string query, CancellationToken ct = default)
    {
        var list = await CallAsync<EcuAddressList>("data.ecus", new Dictionary<string, object?> { ["query"] = query }, ct).ConfigureAwait(false);
        return list.Ecus;
    }

    public Task<ProfilesResult> GetProfilesAsync(CancellationToken ct = default) => CallAsync<ProfilesResult>("data.profiles", null, ct);

    public async Task<IReadOnlyList<LogEntry>> TailLogsAsync(int count, long minSeq, CancellationToken ct = default)
    {
        var tail = await CallAsync<LogTail>("logs.tail", new Dictionary<string, object?> { ["n"] = count, ["min_seq"] = minSeq }, ct).ConfigureAwait(false);
        return tail.Entries;
    }

    public async ValueTask DisposeAsync()
    {
        _rpc.NotificationReceived -= OnNotification;
        _rpc.Closed -= OnClosed;
        if (_owner != null)
        {
            await _owner.DisposeAsync().ConfigureAwait(false);
        }
        else
        {
            await _rpc.DisposeAsync().ConfigureAwait(false);
        }
    }

    // ------------------------------------------------------------------ operation tracking
    private sealed class OperationTracker
    {
        private readonly object _gate = new object();
        private readonly List<EngineEvent> _buffer = new List<EngineEvent>();
        private IProgress<ProgressInfo>? _progress;
        private Action<LiveSample>? _sample;
        private bool _attached;

        public TaskCompletionSource<EngineEvent> Finished { get; } =
            new TaskCompletionSource<EngineEvent>(TaskCreationOptions.RunContinuationsAsynchronously);

        public void Push(EngineEvent engineEvent)
        {
            lock (_gate)
            {
                if (!_attached)
                {
                    _buffer.Add(engineEvent);
                    return;
                }
            }

            Deliver(engineEvent);
        }

        public void Attach(IProgress<ProgressInfo>? progress, Action<LiveSample>? onSample)
        {
            List<EngineEvent> replay;
            lock (_gate)
            {
                _progress = progress;
                _sample = onSample;
                _attached = true;
                replay = new List<EngineEvent>(_buffer);
                _buffer.Clear();
            }

            foreach (var engineEvent in replay)
            {
                Deliver(engineEvent);
            }
        }

        private void Deliver(EngineEvent engineEvent)
        {
            switch (engineEvent.Type)
            {
                case EventTypes.OperationProgress:
                    var info = engineEvent.As<ProgressInfo>();
                    if (info != null)
                    {
                        _progress?.Report(info);
                    }

                    break;
                case EventTypes.OperationSample:
                    if (engineEvent.Raw.TryGetProperty("sample", out var raw))
                    {
                        var sample = EngineJson.Deserialize<LiveSample>(raw);
                        if (sample != null)
                        {
                            _sample?.Invoke(sample);
                        }
                    }

                    break;
                case EventTypes.OperationFinished:
                    Finished.TrySetResult(engineEvent);
                    break;
            }
        }
    }
}
