using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.Services;

/// <summary>
/// The shared context every page works in — Vehicle → Connection → Session → results — kept in one observable object
/// instead of static state. Pages read it; only the operations that produce the data write it.
/// </summary>
public sealed class WorkspaceState : ObservableObject
{
    private EngineHello? _hello;
    private CapabilityRegistry _registry = new CapabilityRegistry();
    private ConnectionInfo? _connection;
    private EmulatorStatus _emulator = new EmulatorStatus();
    private string _profileId = "generic_obd2";
    private string? _vin;
    private ScanResult? _lastScan;

    public ObservableCollection<VehicleProfileInfo> Profiles { get; } = new ObservableCollection<VehicleProfileInfo>();

    public EngineHello? Hello
    {
        get => _hello;
        set => SetProperty(ref _hello, value);
    }

    public CapabilityRegistry Registry
    {
        get => _registry;
        set => SetProperty(ref _registry, value);
    }

    public ConnectionInfo? Connection
    {
        get => _connection;
        set
        {
            if (SetProperty(ref _connection, value))
            {
                OnPropertyChanged(nameof(IsConnected));
                OnPropertyChanged(nameof(IsSimulation));
                OnPropertyChanged(nameof(ConnectionText));
            }
        }
    }

    public EmulatorStatus Emulator
    {
        get => _emulator;
        set => SetProperty(ref _emulator, value);
    }

    public string ProfileId
    {
        get => _profileId;
        set => SetProperty(ref _profileId, value);
    }

    public string? Vin
    {
        get => _vin;
        set => SetProperty(ref _vin, value);
    }

    public ScanResult? LastScan
    {
        get => _lastScan;
        set => SetProperty(ref _lastScan, value);
    }

    public bool IsConnected => Connection != null && Connection.Connected;

    /// <summary>True whenever the open connection is the bundled emulator: data on screen is then sample data.</summary>
    public bool IsSimulation => IsConnected && Connection != null && Connection.Simulator;

    public string ConnectionText
    {
        get
        {
            if (!IsConnected || Connection == null)
            {
                return "Not connected";
            }

            var ecu = Connection.EcuConnected ? "ECU responding" : "no ECU answer";
            return Connection.Target + " · " + ecu;
        }
    }
}
