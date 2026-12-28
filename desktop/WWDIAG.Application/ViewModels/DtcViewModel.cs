using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class DtcRow
{
    public DtcRow(DtcEntry entry)
    {
        Entry = entry;
        Code = entry.Code;
        Kind = entry.Kind;
        Ecu = string.IsNullOrEmpty(entry.EcuName) ? entry.Ecu : entry.Ecu + " · " + entry.EcuName;
        Description = entry.Texts.Count == 0
            ? "No description in the bundled tables"
            : entry.Texts[0].Text + (entry.Texts.Count > 1 ? "  (+" + (entry.Texts.Count - 1) + " more)" : "");
    }

    public DtcEntry Entry { get; }
    public string Code { get; }
    public string Kind { get; }
    public string Ecu { get; }
    public string Description { get; }
}

public sealed class DtcViewModel : OperationPageViewModel
{
    private readonly IDialogService _dialogs;
    private DtcRow? _selected;
    private string _status = "";
    private bool _hasRead;

    public DtcViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui, IDialogService dialogs)
        : base("dtc", "Trouble codes", "IconWarning", api, workspace, ui)
    {
        _dialogs = dialogs;
        ReadCommand = Command(ReadAsync);
        ClearCommand = Command(ClearAsync);
    }

    public AsyncRelayCommand ReadCommand { get; }
    public AsyncRelayCommand ClearCommand { get; }
    public ObservableCollection<DtcRow> Rows { get; } = new ObservableCollection<DtcRow>();
    public ObservableCollection<DtcText> SelectedTexts { get; } = new ObservableCollection<DtcText>();

    public string Status
    {
        get => _status;
        private set => SetProperty(ref _status, value);
    }

    public bool HasRead
    {
        get => _hasRead;
        private set
        {
            if (SetProperty(ref _hasRead, value))
            {
                OnPropertyChanged(nameof(ShowEmptyResult));
            }
        }
    }

    /// <summary>Read succeeded and the vehicle reported no codes (distinct from "not read yet" and from an error).</summary>
    public bool ShowEmptyResult => HasRead && Rows.Count == 0;

    public DtcRow? Selected
    {
        get => _selected;
        set
        {
            if (SetProperty(ref _selected, value))
            {
                SelectedTexts.Clear();
                if (value != null)
                {
                    foreach (var text in value.Entry.Texts)
                    {
                        SelectedTexts.Add(text);
                    }
                }
            }
        }
    }

    private async Task ReadAsync(CancellationToken ct)
    {
        Error = null;
        RequireConnection();
        IsBusy = true;
        try
        {
            var result = await Api.ReadDtcsAsync(CreateProgress(), ct);
            ShowResult(result);
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }

    public void ShowResult(DtcReadResult result)
    {
        Rows.Clear();
        Selected = null;
        foreach (var entry in result.Entries)
        {
            Rows.Add(new DtcRow(entry));
        }

        HasRead = true;
        OnPropertyChanged(nameof(ShowEmptyResult));
        Status = result.Total == 0
            ? "The vehicle reported no stored, pending or permanent trouble codes."
            : result.UniqueCodes.Count + " distinct code(s) in " + result.Total + " entries.";
    }

    /// <summary>Two steps by design: the engine issues a confirmation, the user must accept it, only then is Mode 04 sent.</summary>
    private async Task ClearAsync(CancellationToken ct)
    {
        Error = null;
        RequireConnection();
        var confirmation = await Api.RequestConfirmationAsync("obd.dtc.clear", ct);
        var accepted = await _dialogs.ConfirmAsync(new ConfirmDialogModel(
            "Clear trouble codes?",
            confirmation.Summary,
            confirmation.Warnings,
            "Clear codes",
            true,
            confirmation.Safety.ToUpperInvariant() + " OPERATION"));
        if (!accepted)
        {
            Status = "Cancelled. Nothing was changed in the vehicle.";
            return;
        }

        IsBusy = true;
        try
        {
            var result = await Api.ClearDtcsAsync(confirmation.Token, ct);
            if (result.Cleared)
            {
                Status = "Cleared by: " + string.Join(", ", result.Ecus) + ". Reading the codes again…";
                var reread = await Api.ReadDtcsAsync(CreateProgress(), ct);
                ShowResult(reread);
                Status = "Cleared by: " + string.Join(", ", result.Ecus) + ". " + Status;
            }
            else
            {
                var refused = result.Refused.Count > 0
                    ? " Refused by " + string.Join(", ", result.Refused.Select(r => r.Ecu + (r.Nrc == null ? "" : " (code " + r.Nrc + ")"))) + "."
                    : "";
                Status = "The vehicle did not confirm the clear request." + refused + " Nothing is reported as cleared.";
            }
        }
        finally
        {
            IsBusy = false;
            ResetProgress();
        }
    }
}
