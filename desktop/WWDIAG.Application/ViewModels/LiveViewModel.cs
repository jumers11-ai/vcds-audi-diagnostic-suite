using System.Collections.ObjectModel;
using System.Globalization;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

/// <summary>One live value; updates in place so the table does not flicker.</summary>
public sealed class MetricRow : ObservableObject
{
    private string _value = "—";

    public MetricRow(string key)
    {
        Key = key;
        Label = MetricFormatting.Humanize(key);
        Unit = MetricFormatting.Unit(key);
    }

    public string Key { get; }
    public string Label { get; }
    public string Unit { get; }

    public string Value
    {
        get => _value;
        set => SetProperty(ref _value, value);
    }
}

public sealed class LiveViewModel : OperationPageViewModel
{
    private string _pids = "";
    private string _interval = "1";
    private string _status = "";
    private int _samples;
    private string _elapsed = "";
    private string _cycle = "";
    private string _savedFile = "";
    private bool _pidsTouched;
    private readonly Dictionary<string, MetricRow> _rows = new Dictionary<string, MetricRow>();

    public LiveViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("live", "Live data", "IconGauge", api, workspace, ui)
    {
        StartCommand = Command(StartAsync);
        StopCommand = new RelayCommand(() => StartCommand.Cancel());
    }

    public AsyncRelayCommand StartCommand { get; }
    public RelayCommand StopCommand { get; }
    public ObservableCollection<MetricRow> Rows { get; } = new ObservableCollection<MetricRow>();

    public string Pids
    {
        get => _pids;
        set
        {
            if (SetProperty(ref _pids, value))
            {
                _pidsTouched = true;
            }
        }
    }

    public string Interval
    {
        get => _interval;
        set => SetProperty(ref _interval, value);
    }

    public string Status
    {
        get => _status;
        private set => SetProperty(ref _status, value);
    }

    public int Samples
    {
        get => _samples;
        private set => SetProperty(ref _samples, value);
    }

    public string Elapsed
    {
        get => _elapsed;
        private set => SetProperty(ref _elapsed, value);
    }

    public string Cycle
    {
        get => _cycle;
        private set => SetProperty(ref _cycle, value);
    }

    public string SavedFile
    {
        get => _savedFile;
        private set => SetProperty(ref _savedFile, value);
    }

    public override Task ActivateAsync()
    {
        if (!_pidsTouched && !StartCommand.IsRunning)
        {
            var profile = SelectedProfile;
            _pids = profile == null ? "" : string.Join(",", profile.LivePids);
            OnPropertyChanged(nameof(Pids));
        }

        return Task.CompletedTask;
    }

    private async Task StartAsync(CancellationToken ct)
    {
        Error = null;
        RequireConnection();
        if (!double.TryParse(Interval, NumberStyles.Float, CultureInfo.InvariantCulture, out var seconds) || seconds < 0.2)
        {
            throw new EngineException(EngineError.Local("E_UI_INPUT", "Invalid interval", "'" + Interval + "' cannot be used as an interval.",
                "The interval must be a number of seconds, at least 0.2.", "Enter a value such as 1 or 0.5."));
        }

        Rows.Clear();
        _rows.Clear();
        Samples = 0;
        SavedFile = "";
        IsBusy = true;
        Status = "Recording… press Stop to end the run and save the session.";
        var request = new LiveRequest
        {
            Vehicle = Workspace.ProfileId,
            Interval = seconds,
            Pids = Pids.Split(new[] { ',', ' ', ';' }, StringSplitOptions.RemoveEmptyEntries).ToList(),
        };
        try
        {
            var result = await Api.RunLiveAsync(request, CreateProgress(), sample => Ui.Post(() => Apply(sample)), ct);
            Workspace.LastScan = result;
            if (result.Files.TryGetValue("live_jsonl", out var path))
            {
                SavedFile = path;
            }

            Status = result.Success
                ? "Stopped. " + result.Samples + " samples were saved."
                : "The run ended without samples.";
            if (result.Problem != null)
            {
                Error = ErrorPresenter.FromEngine(result.Problem);
            }
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }

    /// <summary>Applies one sample. Must run on the UI thread (StartAsync posts it there).</summary>
    public void Apply(LiveSample sample)
    {
        Samples = sample.N;
        Elapsed = sample.ElapsedS.ToString("0.0", CultureInfo.InvariantCulture) + " s";
        Cycle = sample.CycleMs + " ms";
        foreach (var pair in sample.Metrics.OrderBy(p => p.Key))
        {
            if (MetricFormatting.IsLegacyAlias(pair.Key) || pair.Value.ValueKind == System.Text.Json.JsonValueKind.Object
                || pair.Value.ValueKind == System.Text.Json.JsonValueKind.Array)
            {
                continue;
            }

            if (!_rows.TryGetValue(pair.Key, out var row))
            {
                row = new MetricRow(pair.Key);
                _rows[pair.Key] = row;
                Rows.Add(row);
            }

            row.Value = MetricFormatting.Format(pair.Value);
        }
    }
}
