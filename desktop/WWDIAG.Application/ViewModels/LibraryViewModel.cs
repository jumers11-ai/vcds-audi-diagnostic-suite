using System.Collections.ObjectModel;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class SourceOption
{
    public SourceOption(string id, string label)
    {
        Id = id;
        Label = label;
    }

    public string Id { get; }
    public string Label { get; }
}

/// <summary>Search the reference data that ships with the repository: DTC text tables and the VAG UDS CAN-ID table.</summary>
public sealed class LibraryViewModel : PageViewModel
{
    private string _dtcQuery = "";
    private SourceOption? _selectedSource;
    private string _ecuQuery = "";
    private string _dtcStatus = "";
    private bool _loaded;

    public LibraryViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("library", "Library", "IconBook", api, workspace, ui)
    {
        SearchDtcCommand = Command(SearchDtcAsync);
        SearchEcuCommand = Command(SearchEcuAsync);
        Sources.Add(new SourceOption("", "All tables"));
        _selectedSource = Sources[0];
    }

    public AsyncRelayCommand SearchDtcCommand { get; }
    public AsyncRelayCommand SearchEcuCommand { get; }
    public ObservableCollection<SourceOption> Sources { get; } = new ObservableCollection<SourceOption>();
    public ObservableCollection<KeyValueRow> Stats { get; } = new ObservableCollection<KeyValueRow>();
    public ObservableCollection<DtcText> DtcResults { get; } = new ObservableCollection<DtcText>();
    public ObservableCollection<EcuAddress> EcuRows { get; } = new ObservableCollection<EcuAddress>();

    public string DtcQuery
    {
        get => _dtcQuery;
        set => SetProperty(ref _dtcQuery, value);
    }

    public SourceOption? SelectedSource
    {
        get => _selectedSource;
        set => SetProperty(ref _selectedSource, value);
    }

    public string EcuQuery
    {
        get => _ecuQuery;
        set => SetProperty(ref _ecuQuery, value);
    }

    public string DtcStatus
    {
        get => _dtcStatus;
        private set => SetProperty(ref _dtcStatus, value);
    }

    public override async Task ActivateAsync()
    {
        if (_loaded)
        {
            return;
        }

        var stats = await Api.GetDtcStatsAsync();
        Stats.Clear();
        foreach (var pair in stats.OrderBy(p => p.Key))
        {
            Stats.Add(new KeyValueRow(pair.Value.Label, pair.Value.Entries.ToString("N0") + (pair.Value.Available ? "" : "  (unavailable)")));
            if (pair.Key != "elaboration")
            {
                Sources.Add(new SourceOption(pair.Key, pair.Value.Label));
            }
        }

        _loaded = true;
        await SearchEcuAsync(CancellationToken.None);
    }

    private async Task SearchDtcAsync(CancellationToken ct)
    {
        Error = null;
        if (string.IsNullOrWhiteSpace(DtcQuery))
        {
            DtcResults.Clear();
            DtcStatus = "Type a code (for example P1102) or a word from the description.";
            return;
        }

        var source = SelectedSource == null || string.IsNullOrEmpty(SelectedSource.Id) ? null : SelectedSource.Id;
        var results = await Api.SearchDtcAsync(DtcQuery.Trim(), source, 200, ct);
        DtcResults.Clear();
        foreach (var result in results)
        {
            DtcResults.Add(result);
        }

        DtcStatus = results.Count == 0 ? "No match." : results.Count + (results.Count >= 200 ? "+ matches (first 200 shown)" : " match(es)");
    }

    private async Task SearchEcuAsync(CancellationToken ct)
    {
        var rows = await Api.GetEcuAddressesAsync(EcuQuery.Trim(), ct);
        EcuRows.Clear();
        foreach (var row in rows)
        {
            EcuRows.Add(row);
        }
    }
}
