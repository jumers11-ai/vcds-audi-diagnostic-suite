using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Globalization;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class SessionRow : ObservableObject
{
    private bool _isChecked;

    public SessionRow(SessionSummary summary)
    {
        Summary = summary;
        SessionId = summary.SessionId;
        Title = string.IsNullOrEmpty(summary.Label) ? summary.SessionId : summary.Label + " · " + summary.SessionId;
        Detail = string.Join(" · ", new[] { summary.Vehicle, summary.State, summary.Vin }.Where(x => !string.IsNullOrEmpty(x)));
        Outcome = summary.Success == true ? "complete" : summary.EcuConnected == true ? "partial" : "no vehicle data";
        Dtc = summary.DtcCount == 0 ? "no DTC" : summary.DtcCount + " DTC";
    }

    public SessionSummary Summary { get; }
    public string SessionId { get; }
    public string Title { get; }
    public string Detail { get; }
    public string Outcome { get; }
    public string Dtc { get; }

    public bool IsChecked
    {
        get => _isChecked;
        set => SetProperty(ref _isChecked, value);
    }
}

public sealed class ComparisonRow
{
    public ComparisonRow(string ecu, string metric, MetricChange change)
    {
        Ecu = ecu;
        Metric = MetricFormatting.Humanize(metric);
        Left = change.Left.HasValue ? MetricFormatting.Format(change.Left.Value) : "—";
        Right = change.Right.HasValue ? MetricFormatting.Format(change.Right.Value) : "—";
        Delta = change.Delta.HasValue ? change.Delta.Value.ToString("+0.##;-0.##;0", CultureInfo.InvariantCulture) : "";
        Changed = change.Changed;
    }

    public string Ecu { get; }
    public string Metric { get; }
    public string Left { get; }
    public string Right { get; }
    public string Delta { get; }
    public bool Changed { get; }
}

public sealed class SessionsViewModel : PageViewModel
{
    private string _directory = "";
    private string _compareTitle = "";
    private string _dtcDiff = "";

    public SessionsViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("sessions", "Sessions", "IconFolder", api, workspace, ui)
    {
        RefreshCommand = Command(_ => LoadAsync());
        CompareCommand = Command(CompareAsync, CanCompare);
    }

    public AsyncRelayCommand RefreshCommand { get; }
    public AsyncRelayCommand CompareCommand { get; }
    public ObservableCollection<SessionRow> Sessions { get; } = new ObservableCollection<SessionRow>();
    public ObservableCollection<ComparisonRow> Comparison { get; } = new ObservableCollection<ComparisonRow>();

    public bool HasSessions => Sessions.Count > 0;
    public bool HasComparison => Comparison.Count > 0 || !string.IsNullOrEmpty(_dtcDiff);

    public string Folder
    {
        get => _directory;
        private set => SetProperty(ref _directory, value);
    }

    public string CompareTitle
    {
        get => _compareTitle;
        private set => SetProperty(ref _compareTitle, value);
    }

    public string DtcDiff
    {
        get => _dtcDiff;
        private set => SetProperty(ref _dtcDiff, value);
    }

    public override Task ActivateAsync()
    {
        return RefreshCommand.ExecuteAsync();
    }

    private bool CanCompare()
    {
        return Sessions.Count(s => s.IsChecked) == 2;
    }

    private async Task LoadAsync()
    {
        var list = await Api.ListSessionsAsync();
        foreach (var old in Sessions)
        {
            old.PropertyChanged -= OnRowChanged;
        }

        Sessions.Clear();
        foreach (var summary in list.Sessions)
        {
            var row = new SessionRow(summary);
            row.PropertyChanged += OnRowChanged;
            Sessions.Add(row);
        }

        Folder = list.Directory;
        OnPropertyChanged(nameof(HasSessions));
        CompareCommand.RaiseCanExecuteChanged();
    }

    private void OnRowChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(SessionRow.IsChecked))
        {
            CompareCommand.RaiseCanExecuteChanged();
        }
    }

    private async Task CompareAsync(CancellationToken ct)
    {
        Error = null;
        var picked = Sessions.Where(s => s.IsChecked).Select(s => s.SessionId).OrderBy(id => id, StringComparer.Ordinal).ToList();
        if (picked.Count != 2)
        {
            return;
        }

        var diff = await Api.CompareSessionsAsync(picked[0], picked[1], ct);
        Comparison.Clear();
        foreach (var ecu in diff.Ecus)
        {
            foreach (var metric in ecu.Value)
            {
                Comparison.Add(new ComparisonRow(ecu.Key, metric.Key, metric.Value));
            }
        }

        CompareTitle = diff.Left + "  →  " + diff.Right;
        DtcDiff = diff.Dtc.Unchanged
            ? "Trouble codes unchanged (" + diff.Dtc.Count + ")"
            : "Only in the first: " + Join(diff.Dtc.OnlyLeft) + "   ·   only in the second: " + Join(diff.Dtc.OnlyRight);
        OnPropertyChanged(nameof(HasComparison));
    }

    private static string Join(List<string> codes)
    {
        return codes.Count == 0 ? "—" : string.Join(", ", codes);
    }
}
