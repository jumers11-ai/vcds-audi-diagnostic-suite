using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

/// <summary>The bundled ELM327 emulator as a virtual adapter: try every page without a car or a real adapter.</summary>
public sealed class EmulatorViewModel : OperationPageViewModel
{
    private readonly INavigator _navigator;
    private string _selectedScenario = "car";
    private string _status = "";

    public EmulatorViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui, INavigator navigator)
        : base("emulator", "Simulator", "IconChip", api, workspace, ui)
    {
        _navigator = navigator;
        StartCommand = Command(StartAsync);
        StopCommand = Command(StopAsync);
        StartAndConnectCommand = Command(StartAndConnectAsync);
        OpenScanCommand = new RelayCommand(() => _navigator.Navigate("scan"));
    }

    public AsyncRelayCommand StartCommand { get; }
    public AsyncRelayCommand StopCommand { get; }
    public AsyncRelayCommand StartAndConnectCommand { get; }
    public RelayCommand OpenScanCommand { get; }
    public ObservableCollection<string> Scenarios { get; } = new ObservableCollection<string>();
    public string Notice => Strings.SimulatorNotice;

    public string SelectedScenario
    {
        get => _selectedScenario;
        set => SetProperty(ref _selectedScenario, value);
    }

    public string Status
    {
        get => _status;
        private set => SetProperty(ref _status, value);
    }

    public override async Task ActivateAsync()
    {
        if (Scenarios.Count == 0)
        {
            var scenarios = await Api.GetEmulatorScenariosAsync();
            foreach (var scenario in scenarios)
            {
                Scenarios.Add(scenario);
            }

            if (Scenarios.Count > 0 && !Scenarios.Contains(SelectedScenario))
            {
                SelectedScenario = Scenarios[0];
            }
        }

        Workspace.Emulator = await Api.GetEmulatorStatusAsync();
    }

    private async Task StartAsync(CancellationToken ct)
    {
        Error = null;
        IsBusy = true;
        try
        {
            Workspace.Emulator = await Api.StartEmulatorAsync(SelectedScenario, ct);
            Status = "Simulator running on " + Workspace.Emulator.Host + ":" + Workspace.Emulator.Port + " (scenario '" + Workspace.Emulator.Scenario + "').";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task StopAsync(CancellationToken ct)
    {
        Error = null;
        Workspace.Emulator = await Api.StopEmulatorAsync(ct);
        Status = "Simulator stopped.";
    }

    private async Task StartAndConnectAsync(CancellationToken ct)
    {
        Error = null;
        IsBusy = true;
        try
        {
            var emulator = await Api.StartEmulatorAsync(SelectedScenario, ct);
            Workspace.Emulator = emulator;
            var request = new ConnectRequest { Kind = "tcp", Host = emulator.Host, Port = emulator.Port ?? 0 };
            var info = await Api.OpenConnectionAsync(request, CreateProgress(), ct);
            info.Connected = true;
            Workspace.Connection = info;
            Status = "Connected to the simulator. Every value you see now is sample data.";
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }
}
