using System.Collections.ObjectModel;
using System.Text;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class LogRow
{
    public LogRow(LogEntry entry)
    {
        Seq = entry.Seq;
        Level = entry.Level;
        Time = entry.Ts.Length >= 23 ? entry.Ts.Substring(11, 12) : entry.Ts;
        Action = entry.Action;
        Detail = entry.Detail ?? "";
    }

    public long Seq { get; }
    public string Level { get; }
    public string Time { get; }
    public string Action { get; }
    public string Detail { get; }
}

/// <summary>The technical side of every operation: all adapter commands and their replies. Errors shown elsewhere point here.</summary>
public sealed class LogsViewModel : PageViewModel
{
    public const int Capacity = 3000;
    public static readonly string[] LevelFilters = { "ALL", "INFO", "WARN", "ERROR", "CMD" };

    private readonly List<LogRow> _all = new List<LogRow>();
    private string _level = "ALL";
    private long _lastSeq;

    public LogsViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("logs", "Logs", "IconTerminal", api, workspace, ui)
    {
        ClearCommand = new RelayCommand(() =>
        {
            _all.Clear();
            Rows.Clear();
        });
        api.EventReceived += OnEvent;
    }

    public RelayCommand ClearCommand { get; }
    public ObservableCollection<LogRow> Rows { get; } = new ObservableCollection<LogRow>();
    public IReadOnlyList<string> Levels => LevelFilters;

    public string SelectedLevel
    {
        get => _level;
        set
        {
            if (SetProperty(ref _level, value))
            {
                Rebuild();
            }
        }
    }

    public string AsText()
    {
        var text = new StringBuilder();
        foreach (var row in Rows)
        {
            text.Append(row.Time).Append(' ').Append(row.Level.PadRight(5)).Append(' ').Append(row.Action);
            if (row.Detail.Length > 0)
            {
                text.Append(" | ").Append(row.Detail);
            }

            text.AppendLine();
        }

        return text.ToString();
    }

    public override async Task ActivateAsync()
    {
        var entries = await Api.TailLogsAsync(500, _lastSeq);
        foreach (var entry in entries)
        {
            Add(entry);
        }
    }

    private void OnEvent(object? sender, EngineEvent engineEvent)
    {
        if (engineEvent.Type != EventTypes.Log)
        {
            return;
        }

        var entry = engineEvent.As<LogEntry>();
        if (entry != null)
        {
            Ui.Post(() => Add(entry));
        }
    }

    private void Add(LogEntry entry)
    {
        if (entry.Seq <= _lastSeq)
        {
            return;
        }

        _lastSeq = entry.Seq;
        var row = new LogRow(entry);
        _all.Add(row);
        if (_all.Count > Capacity)
        {
            _all.RemoveAt(0);
        }

        if (Passes(row))
        {
            Rows.Add(row);
            while (Rows.Count > Capacity)
            {
                Rows.RemoveAt(0);
            }
        }
    }

    private bool Passes(LogRow row)
    {
        return _level == "ALL" || string.Equals(row.Level, _level, StringComparison.OrdinalIgnoreCase);
    }

    private void Rebuild()
    {
        Rows.Clear();
        foreach (var row in _all.Where(Passes))
        {
            Rows.Add(row);
        }
    }
}
