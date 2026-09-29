using System.Collections.ObjectModel;
using System.Globalization;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class ConnectionViewModel : OperationPageViewModel
{
    public const string TcpMode = "Wi-Fi adapter (TCP)";
    public const string SerialMode = "USB / Bluetooth adapter (COM port)";

    private readonly INavigator _navigator;
    private string _selectedMode = TcpMode;
    private string _host = "192.168.0.10";
    private string _port = "35000";
    private string _baud = "38400";
    private string _selectedProtocol = "auto";
    private SerialPortInfo? _selectedSerialPort;
    private string _probeText = "";
    private bool _defaultsLoaded;

    public ConnectionViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui, INavigator navigator)
        : base("connection", "Connection", "IconPlug", api, workspace, ui)
    {
        _navigator = navigator;
        ConnectCommand = Command(ConnectAsync);
        DisconnectCommand = Command(_ => DisconnectAsync());
        ProbeCommand = Command(ProbeAsync);
        RefreshPortsCommand = Command(_ => LoadPortsAsync());
        UseSimulatorCommand = new RelayCommand(() => _navigator.Navigate("emulator"));
        Modes = new[] { TcpMode, SerialMode };
    }

    public IReadOnlyList<string> Modes { get; }
    public ObservableCollection<string> Hosts { get; } = new ObservableCollection<string>();
    public ObservableCollection<string> Protocols { get; } = new ObservableCollection<string> { "auto" };
    public ObservableCollection<SerialPortInfo> SerialPorts { get; } = new ObservableCollection<SerialPortInfo>();

    public AsyncRelayCommand ConnectCommand { get; }
    public AsyncRelayCommand DisconnectCommand { get; }
    public AsyncRelayCommand ProbeCommand { get; }
    public AsyncRelayCommand RefreshPortsCommand { get; }
    public RelayCommand UseSimulatorCommand { get; }

    public string SelectedMode
    {
        get => _selectedMode;
        set
        {
            if (SetProperty(ref _selectedMode, value))
            {
                OnPropertyChanged(nameof(IsTcp));
                OnPropertyChanged(nameof(IsSerial));
            }
        }
    }

    public bool IsTcp => _selectedMode == TcpMode;
    public bool IsSerial => _selectedMode == SerialMode;

    public string Host
    {
        get => _host;
        set => SetProperty(ref _host, value);
    }

    public string Port
    {
        get => _port;
        set => SetProperty(ref _port, value);
    }

    public string Baud
    {
        get => _baud;
        set => SetProperty(ref _baud, value);
    }

    public string SelectedProtocol
    {
        get => _selectedProtocol;
        set => SetProperty(ref _selectedProtocol, value);
    }

    public SerialPortInfo? SelectedSerialPort
    {
        get => _selectedSerialPort;
        set => SetProperty(ref _selectedSerialPort, value);
    }

    public string ProbeText
    {
        get => _probeText;
        private set => SetProperty(ref _probeText, value);
    }

    public override async Task ActivateAsync()
    {
        if (_defaultsLoaded)
        {
            return;
        }

        var defaults = await Api.GetAdapterDefaultsAsync();
        Hosts.Clear();
        foreach (var host in defaults.Hosts)
        {
            Hosts.Add(host);
        }

        Protocols.Clear();
        Protocols.Add("auto");
        foreach (var protocol in defaults.Protocols.Where(p => p != "auto"))
        {
            Protocols.Add(protocol);
        }

        if (defaults.Hosts.Count > 0)
        {
            Host = defaults.Hosts[0];
        }

        if (defaults.Ports.Count > 0)
        {
            Port = defaults.Ports[0].ToString(CultureInfo.InvariantCulture);
        }

        Baud = defaults.Baud.ToString(CultureInfo.InvariantCulture);
        _defaultsLoaded = true;
        await LoadPortsAsync();
    }

    private async Task LoadPortsAsync()
    {
        var ports = await Api.GetSerialPortsAsync();
        SerialPorts.Clear();
        foreach (var port in ports)
        {
            SerialPorts.Add(port);
        }

        if (SelectedSerialPort == null && SerialPorts.Count > 0)
        {
            SelectedSerialPort = SerialPorts[0];
        }
    }

    private ConnectRequest BuildRequest()
    {
        var request = new ConnectRequest { Protocol = SelectedProtocol };
        if (IsSerial)
        {
            if (SelectedSerialPort == null)
            {
                throw InputError("Choose a serial port", "No serial port is selected.", "Plug in the adapter (or pair it) and press Refresh ports.");
            }

            request.Kind = "serial";
            request.SerialPort = SelectedSerialPort.Device;
            request.Baud = ParsePositive(Baud, "baud rate");
            return request;
        }

        if (string.IsNullOrWhiteSpace(Host))
        {
            throw InputError("Enter the adapter address", "The host field is empty.", "Type the adapter's IP address, for example 192.168.0.10.");
        }

        request.Kind = "tcp";
        request.Host = Host.Trim();
        request.Port = ParsePositive(Port, "port");
        return request;
    }

    private static int ParsePositive(string text, string what)
    {
        if (!int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out var value) || value <= 0)
        {
            throw InputError("Invalid " + what, "'" + text + "' is not a valid " + what + ".", "Enter a positive whole number.");
        }

        return value;
    }

    private static EngineException InputError(string title, string what, string action)
    {
        return new EngineException(EngineError.Local("E_UI_INPUT", title, what, "The value cannot be used.", action));
    }

    private async Task ConnectAsync(CancellationToken ct)
    {
        Error = null;
        ProbeText = "";
        var request = BuildRequest();
        IsBusy = true;
        ProgressText = "Connecting…";
        ProgressFraction = -1;
        try
        {
            var info = await Api.OpenConnectionAsync(request, CreateProgress(), ct);
            info.Connected = true;
            Workspace.Connection = info;
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }

    private async Task DisconnectAsync()
    {
        await Api.CloseConnectionAsync();
        Workspace.Connection = null;
    }

    private async Task ProbeAsync(CancellationToken ct)
    {
        Error = null;
        var request = BuildRequest();
        IsBusy = true;
        try
        {
            var result = await Api.ProbeAsync(request, ct);
            ProbeText = "Adapter answered: " + result.Reply.Replace('\n', ' ');
        }
        finally
        {
            IsBusy = false;
        }
    }
}
