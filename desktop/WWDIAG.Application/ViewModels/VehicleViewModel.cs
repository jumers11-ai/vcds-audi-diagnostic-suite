using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class VehicleViewModel : OperationPageViewModel
{
    private string? _vin;
    private bool _identified;

    public VehicleViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base("vehicle", "Vehicle", "IconCar", api, workspace, ui)
    {
        IdentifyCommand = Command(IdentifyAsync);
    }

    public AsyncRelayCommand IdentifyCommand { get; }
    public ObservableCollection<KeyValueRow> Info { get; } = new ObservableCollection<KeyValueRow>();

    public string? Vin
    {
        get => _vin;
        private set
        {
            if (SetProperty(ref _vin, value))
            {
                OnPropertyChanged(nameof(HasVin));
            }
        }
    }

    public bool HasVin => !string.IsNullOrEmpty(_vin);

    public bool Identified
    {
        get => _identified;
        private set => SetProperty(ref _identified, value);
    }

    public override Task ActivateAsync()
    {
        if (!Identified && Workspace.LastScan != null)
        {
            Vin = Workspace.LastScan.Vin;
        }

        return Task.CompletedTask;
    }

    private async Task IdentifyAsync(CancellationToken ct)
    {
        Error = null;
        RequireConnection();
        IsBusy = true;
        try
        {
            var result = await Api.IdentifyAsync(CreateProgress(), ct);
            Vin = result.Vin;
            Workspace.Vin = result.Vin;
            Info.Clear();
            foreach (var pair in result.Info.OrderBy(p => p.Key))
            {
                Info.Add(new KeyValueRow(MetricFormatting.Humanize(pair.Key), MetricFormatting.Format(pair.Value)));
            }

            Identified = true;
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }
}
