using System.Text.Json;

namespace WWDIAG.Core.Models;

/// <summary>A notification pushed by the engine (log line, operation progress/sample/finish, state change).</summary>
public sealed class EngineEvent
{
    public EngineEvent(JsonElement raw)
    {
        Raw = raw;
        Type = raw.TryGetProperty("type", out var t) && t.ValueKind == JsonValueKind.String ? t.GetString() ?? "" : "";
        OpId = raw.TryGetProperty("op_id", out var o) && o.ValueKind == JsonValueKind.String ? o.GetString() : null;
    }

    public JsonElement Raw { get; }
    public string Type { get; }
    public string? OpId { get; }

    public T? As<T>()
    {
        return EngineJson.Deserialize<T>(Raw);
    }
}

public static class EventTypes
{
    public const string Log = "log";
    public const string OperationStarted = "operation.started";
    public const string OperationProgress = "operation.progress";
    public const string OperationSample = "operation.sample";
    public const string OperationFinished = "operation.finished";
    public const string ConnectionChanged = "connection.changed";
    public const string EmulatorChanged = "emulator.changed";
}
