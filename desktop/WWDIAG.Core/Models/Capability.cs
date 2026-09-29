using System.Text.Json;

namespace WWDIAG.Core.Models;

public static class CapabilityStatus
{
    public const string Existing = "EXISTING";
    public const string ExistingNeedsRefactor = "EXISTING_NEEDS_REFACTOR";
    public const string Partial = "PARTIAL";
    public const string Future = "FUTURE";
    public const string Unknown = "UNKNOWN";
}

public static class CapabilityState
{
    public const string Integrated = "integrated";
    public const string Reference = "reference";
    public const string Planned = "planned";
    public const string NotMigrated = "not_migrated";
}

/// <summary>One audited function of the original repository (see docs/wwdiag/capabilities.json).</summary>
public sealed class Capability
{
    public string Id { get; set; } = "";
    public string Title { get; set; } = "";
    public string Module { get; set; } = "";
    public string Category { get; set; } = "";
    public string Status { get; set; } = CapabilityStatus.Unknown;
    public string Safety { get; set; } = "none";
    public List<string> Origin { get; set; } = new();
    public string Verified { get; set; } = "";
    public string? UiPage { get; set; }
    public string WwdiagState { get; set; } = "";
    public string Notes { get; set; } = "";

    /// <summary>Works today in WWDIAG (engine + UI), as opposed to reference code or roadmap items.</summary>
    public bool IsAvailable =>
        WwdiagState == CapabilityState.Integrated && Status != CapabilityStatus.Future;
}

public sealed class CapabilityRegistry
{
    public int Schema { get; set; }
    public string AuditedCommit { get; set; } = "";
    public Dictionary<string, string> Statuses { get; set; } = new();
    public Dictionary<string, string> Pages { get; set; } = new();
    public List<Capability> Capabilities { get; set; } = new();

    public static CapabilityRegistry FromJson(string json)
    {
        var registry = JsonSerializer.Deserialize<CapabilityRegistry>(json, EngineJson.Options);
        return registry ?? new CapabilityRegistry();
    }
}
