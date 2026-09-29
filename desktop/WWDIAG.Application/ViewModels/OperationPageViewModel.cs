using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

/// <summary>Shared behaviour of pages that run engine operations: progress display, profile choice, connection check.</summary>
public abstract class OperationPageViewModel : PageViewModel
{
    private string _progressText = "";
    private double _progressFraction = -1;
    private string _stepText = "";

    protected OperationPageViewModel(string id, string title, string icon, IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
        : base(id, title, icon, api, workspace, ui)
    {
    }

    public string ProgressText
    {
        get => _progressText;
        protected set => SetProperty(ref _progressText, value);
    }

    /// <summary>0..1, or -1 when the amount of work is unknown.</summary>
    public double ProgressFraction
    {
        get => _progressFraction;
        protected set
        {
            if (SetProperty(ref _progressFraction, value))
            {
                OnPropertyChanged(nameof(IsProgressDeterminate));
            }
        }
    }

    public bool IsProgressDeterminate => _progressFraction >= 0;

    public string StepText
    {
        get => _stepText;
        protected set => SetProperty(ref _stepText, value);
    }

    public IEnumerable<VehicleProfileInfo> Profiles => Workspace.Profiles;

    public VehicleProfileInfo? SelectedProfile
    {
        get => Workspace.Profiles.FirstOrDefault(p => p.Id == Workspace.ProfileId);
        set
        {
            if (value != null)
            {
                Workspace.ProfileId = value.Id;
                OnPropertyChanged(nameof(SelectedProfile));
            }
        }
    }

    protected IProgress<ProgressInfo> CreateProgress()
    {
        // Progress<T> captures the UI synchronization context because commands run on the UI thread.
        return new Progress<ProgressInfo>(info =>
        {
            ProgressText = info.Message;
            ProgressFraction = info.Fraction;
            StepText = info.Step > 0 ? "step " + info.Step : "";
        });
    }

    protected void ResetProgress()
    {
        ProgressText = "";
        ProgressFraction = -1;
        StepText = "";
    }

    protected void RequireConnection()
    {
        if (!Workspace.IsConnected)
        {
            throw new EngineException(EngineError.Local(
                "E_NOT_CONNECTED",
                "Not connected",
                "This function needs an open adapter connection.",
                "No connection is open.",
                "Open a connection on the Connection page first (or start the simulator)."));
        }
    }
}
