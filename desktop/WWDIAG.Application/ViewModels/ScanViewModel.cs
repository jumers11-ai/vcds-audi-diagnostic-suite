using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class ScanViewModel : OperationPageViewModel
{
    private string _label = "baseline";
    private string _state = "ignition_on";
    private string _note = "";
    private string _status = "";
    private ScanResult? _result;

    public ScanViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("scan", "Scan", "IconScan", api, workspace, ui)
    {
        StartCommand = Command(StartAsync);
        CancelCommand = new RelayCommand(() => StartCommand.Cancel());
    }

    public AsyncRelayCommand StartCommand { get; }
    public RelayCommand CancelCommand { get; }
    public IReadOnlyList<string> States => Strings.VehicleStates;
    public ObservableCollection<string> Messages { get; } = new ObservableCollection<string>();
    public ObservableCollection<KeyValueRow> Summary { get; } = new ObservableCollection<KeyValueRow>();
    public ObservableCollection<KeyValueRow> Files { get; } = new ObservableCollection<KeyValueRow>();

    public string Label
    {
        get => _label;
        set => SetProperty(ref _label, value);
    }

    public string State
    {
        get => _state;
        set => SetProperty(ref _state, value);
    }

    public string Note
    {
        get => _note;
        set => SetProperty(ref _note, value);
    }

    public string Status
    {
        get => _status;
        private set => SetProperty(ref _status, value);
    }

    public ScanResult? Result
    {
        get => _result;
        private set
        {
            if (SetProperty(ref _result, value))
            {
                OnPropertyChanged(nameof(HasResult));
                OnPropertyChanged(nameof(Problem));
                OnPropertyChanged(nameof(HasProblem));
            }
        }
    }

    public bool HasResult => _result != null;

    public UserFacingError? Problem => _result?.Problem == null ? null : ErrorPresenter.FromEngine(_result.Problem);
    public bool HasProblem => Problem != null;

    private async Task StartAsync(CancellationToken ct)
    {
        Error = null;
        Result = null;
        Summary.Clear();
        Files.Clear();
        Messages.Clear();
        RequireConnection();
        IsBusy = true;
        Status = "Scanning… (read-only: nothing is changed in the vehicle)";
        var inner = CreateProgress();
        var progress = new Progress<ProgressInfo>(info =>
        {
            inner.Report(info);
            Messages.Add(info.Message);
            while (Messages.Count > 8)
            {
                Messages.RemoveAt(0);
            }
        });
        try
        {
            var request = new ScanRequest { Vehicle = Workspace.ProfileId, Label = Label, State = State, Note = Note };
            var result = await Api.ScanAsync(request, progress, ct);
            Result = result;
            Workspace.LastScan = result;
            if (!string.IsNullOrEmpty(result.Vin))
            {
                Workspace.Vin = result.Vin;
            }

            Fill(result);
            Status = result.Success ? "Scan complete. The session was saved." : "The scan finished without vehicle data. The session was saved.";
        }
        catch (OperationCanceledException)
        {
            Status = "Cancelled. Nothing was saved and nothing was changed in the vehicle.";
            throw;
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }

    private void Fill(ScanResult result)
    {
        Summary.Add(new KeyValueRow("VIN", string.IsNullOrEmpty(result.Vin) ? "not reported" : result.Vin));
        Summary.Add(new KeyValueRow("ECU", result.EcuConnected ? "responding" : "no answer"));
        Summary.Add(new KeyValueRow("Protocol", result.ProtocolUsed ?? "unknown"));
        Summary.Add(new KeyValueRow("Supported Mode 01 PIDs", result.SupportedPidsMode01.ToString()));
        Summary.Add(new KeyValueRow("Commands sent", result.Commands.ToString()));
        Summary.Add(new KeyValueRow("Trouble codes", result.DtcAll.Count == 0 ? "none reported" : string.Join(", ", result.DtcAll)));
        if (result.Simulator)
        {
            Summary.Add(new KeyValueRow("Source", "SIMULATOR — sample data, not a real vehicle"));
        }

        foreach (var pair in result.Files)
        {
            Files.Add(new KeyValueRow(pair.Key, pair.Value));
        }
    }
}
