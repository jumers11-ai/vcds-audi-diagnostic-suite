using System.Collections.ObjectModel;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class CapabilityRow
{
    public CapabilityRow(Capability capability)
    {
        Title = capability.Title;
        Status = capability.Status;
        StatusText = capability.Status.Replace('_', ' ');
        Safety = capability.Safety;
        Notes = capability.Notes;
        Origin = string.Join(", ", capability.Origin);
        Verified = capability.Verified switch
        {
            "V" => "verified by execution",
            "I" => "source read only",
            "U" => "unknown",
            _ => "not in the repository",
        };
    }

    public string Title { get; }
    public string Status { get; }
    public string StatusText { get; }
    public string Safety { get; }
    public string Notes { get; }
    public string Origin { get; }
    public string Verified { get; }
    public bool HasNotes => !string.IsNullOrWhiteSpace(Notes);
    public bool HasOrigin => !string.IsNullOrWhiteSpace(Origin);
}

public sealed class CapabilityGroup
{
    public CapabilityGroup(string title, string description, IEnumerable<CapabilityRow> rows)
    {
        Title = title;
        Description = description;
        Rows = new ObservableCollection<CapabilityRow>(rows);
    }

    public string Title { get; }
    public string Description { get; }
    public ObservableCollection<CapabilityRow> Rows { get; }
    public int Count => Rows.Count;
}

/// <summary>
/// The honest page: everything the audit found, grouped by what it means for the user. Anything that is not
/// implemented is listed here as FUTURE or reference code — never as a working screen.
/// </summary>
public sealed class RoadmapViewModel : PageViewModel
{
    public RoadmapViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("roadmap", "Roadmap", "IconMap", api, workspace, ui)
    {
    }

    public ObservableCollection<CapabilityGroup> Groups { get; } = new ObservableCollection<CapabilityGroup>();

    public string AuditNote { get; private set; } = "";

    public override Task ActivateAsync()
    {
        Build(Workspace.Registry);
        return Task.CompletedTask;
    }

    public void Build(CapabilityRegistry registry)
    {
        Groups.Clear();
        AuditNote = string.IsNullOrEmpty(registry.AuditedCommit)
            ? ""
            : "Based on the audit of repository commit " + registry.AuditedCommit.Substring(0, Math.Min(7, registry.AuditedCommit.Length)) + ".";
        OnPropertyChanged(nameof(AuditNote));

        Add(registry, CapabilityState.Integrated, "Works in WWDIAG", "Available through the engine and the pages in the sidebar.");
        Add(registry, CapabilityState.Reference, "Reference code, not runnable from WWDIAG",
            "Kept in the repository (native firmware sources, opendbc headers, emulator plugins). Needs hardware or another toolchain.");
        Add(registry, CapabilityState.Planned, "Planned — not implemented",
            "Present in the original README or in the product goal, but no working code exists. Nothing on this list is available yet.");
        Add(registry, CapabilityState.NotMigrated, "Deliberately not migrated",
            "Superseded, unsafe or misleading code kept under legacy/ for reference.");
    }

    private void Add(CapabilityRegistry registry, string state, string title, string description)
    {
        var rows = registry.Capabilities.Where(c => c.WwdiagState == state).Select(c => new CapabilityRow(c)).ToList();
        if (rows.Count > 0)
        {
            Groups.Add(new CapabilityGroup(title, description, rows));
        }
    }
}
